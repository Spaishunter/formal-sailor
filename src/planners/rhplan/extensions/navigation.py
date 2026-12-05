"""Naive navigation: the policy sets a pointer, a naive controller sails it.

Without it, an MDP heading action is the compass heading the autopilot holds
for a whole step: if the wind turns and the heading falls into the no-go cone,
the drone stalls there (and drifts) until the next step. With
``naive_navigation`` (scenario key; ``sailor-rhplan ... --naive_navigation
NAME``) the action is a **pointer**, the direction to make progress in, and a
controller turns it into a heading every engine step from the wind where the
drone is. A pointer inside the no-go cone is sailed close-hauled or by tacking
instead.

The same controller runs in the window-MDP rollouts (``BatchSim.run`` and
``TorchBatchSim.run`` with ``steer=``) and in the executed missions
(``base.policy.MDPPolicy``), so the model predicts what the controller
does. Its state (the tack, the last tack time) starts fresh at every step
boundary, as each rollout does.

``Controllers`` is the parent class; the naive policies are its children:

- ``DirectController``: steer the pointer; inside the no-go cone, close-hauled
  on the tack nearer to the pointer;
- ``TackingController``: the same, but beating towards a pointer in the cone
  it tacks every ``tack_hours`` (the naive sailor of ``baselines.course.NaivePolicy``);
- ``VMGController``: the heading with the best velocity made good along the
  pointer on the vessel's polar (beats upwind, broad-reaches downwind);
- ``LineController``: line following (Jaulin & Le Bars) along the pointer's
  line through the step's start point: steers back to the line, and beating it
  tacks only when it gets more than ``corridor_km`` off the line.

``steer`` works on numpy arrays and on PyTorch tensors alike (the batch
simulators' two copies of the physics), so a controller is written once.
"""

from __future__ import annotations

import sys

import numpy as np

from simulator.utils.angles import wrap180


def _is_numpy(a) -> bool:
    return isinstance(a, (np.ndarray, np.generic, float, int))


def _xp(like):
    """numpy, or torch for a tensor: both have sin, cos, arctan, deg2rad, rad2deg."""
    return np if _is_numpy(like) else sys.modules["torch"]


def _where(cond, a, b, like):
    """``where`` for numpy arrays or torch tensors; ``a``/``b`` may be scalars."""
    if _is_numpy(like):
        return np.where(cond, a, b)
    torch = sys.modules["torch"]
    t = lambda v: v if torch.is_tensor(v) else torch.full_like(like, float(v))  # noqa: E731
    return torch.where(cond, t(a), t(b))


class Controllers:
    """Parent class of the naive pointer controllers.

    A controller is stateless between missions; its per-particle state lives
    in the dict that ``start`` returns and ``steer`` updates, so one instance
    steers millions of rollouts and one executed drone alike.

    ``steer(pointer, wind_from, t_s, x_km, y_km, state, vessel) -> (heading,
    state)``: every argument an array of the same shape and backend (numpy or
    torch), compass degrees, ``t_s`` seconds, the position in km (x east, y
    north); ``vessel`` the vessel class (its ``pointing_angle_deg`` and polar).
    Subclasses override ``steer`` and, if they keep state, ``start``."""

    #: short name for ``--naive_navigation`` (the class name works too)
    name = "controllers"

    def __init__(self, margin_deg: float = 5.0):
        #: degrees off the wind beyond the pointing angle when close-hauled
        self.margin_deg = float(margin_deg)

    def settings(self) -> dict:
        """What the window MDP depends on (part of the model cache key)."""
        return dict(controller=type(self).__name__, margin_deg=self.margin_deg)

    def start(self, t_s, x_km, y_km) -> dict:
        """Per-particle state at a step boundary (start times and positions)."""
        return {}

    def close_deg(self, vessel) -> float:
        return float(vessel.pointing_angle_deg) + self.margin_deg

    def steer(self, pointer, wind_from, t_s, x_km, y_km, state: dict, vessel):
        raise NotImplementedError

    def __repr__(self) -> str:
        args = ", ".join(f"{k}={v}" for k, v in self.settings().items() if k != "controller")
        return f"{type(self).__name__}({args})"


class DirectController(Controllers):
    """Steer the pointer. If it lies in the no-go cone (closer than
    ``pointing_angle_deg + margin_deg`` to the wind), sail close-hauled on the
    tack nearer to it (dead upwind: wind on port, heading = wind + angle).
    Stateless: no tacking timer, so it holds one tack while the pointer stays
    upwind and the wind does not swing across it."""

    name = "direct"

    def steer(self, pointer, wind_from, t_s, x_km, y_km, state, vessel):
        close = self.close_deg(vessel)
        rel = wrap180(pointer - wind_from)                 # + : pointer clockwise of the wind
        side = _where(rel >= 0, 1.0, -1.0, like=t_s)
        inside = abs(rel) < close
        heading = _where(inside, (wind_from + side * close) % 360.0, pointer, like=t_s)
        return heading, state


class TackingController(Controllers):
    """The naive sailor on a pointer: steer it; if it lies in the no-go cone,
    beat close-hauled, starting on the tack nearer to the pointer and tacking
    every ``tack_hours``. When the pointer leaves the cone (a wind shift), it
    steers the pointer again and the next beat starts fresh."""

    name = "tacking"

    def __init__(self, tack_hours: float = 2.0, margin_deg: float = 5.0):
        super().__init__(margin_deg)
        self.tack_hours = float(tack_hours)

    def settings(self) -> dict:
        return dict(super().settings(), tack_hours=self.tack_hours)

    def start(self, t_s, x_km, y_km) -> dict:
        return dict(side=t_s * 0.0, last=t_s * 1.0)         # side 0: not beating

    def steer(self, pointer, wind_from, t_s, x_km, y_km, state, vessel):
        close = self.close_deg(vessel)
        side, last = state["side"], state["last"]
        rel = wrap180(pointer - wind_from)
        inside = abs(rel) < close
        nearer = _where(rel >= 0, 1.0, -1.0, like=t_s)
        fresh = inside & (side == 0)
        due = inside & (side != 0) & (t_s - last >= self.tack_hours * 3600.0)
        side = _where(fresh, nearer, _where(due, -side, side, like=t_s), like=t_s)
        last = _where(fresh | due, t_s, last, like=t_s)
        side = _where(inside, side, 0.0, like=t_s)
        heading = _where(inside, (wind_from + side * close) % 360.0, pointer, like=t_s)
        return heading, dict(side=side, last=last)


class VMGController(Controllers):
    """The heading with the best velocity made good along the pointer:
    ``polar_ratio(TWA) * cos(heading - pointer)`` is largest, on the pointer's
    side of the wind. Upwind that beats at the best VMG angle (not hard on the
    wind), downwind it broad-reaches instead of running dead downwind. The
    best angle depends only on the angle between pointer and wind, so it is
    tabulated per degree from the vessel's polar (flat water, below the speed
    cap). Stateless like ``DirectController``."""

    name = "vmg"

    def __init__(self, margin_deg: float = 0.0):
        super().__init__(margin_deg)
        self._tables: dict = {}

    def table(self, vessel) -> np.ndarray:
        """Best true wind angle (deg, float [181]) for a pointer 0..180 deg off the wind."""
        key = vessel.__name__
        if key not in self._tables:
            twa = np.arange(self.close_deg(vessel), 180.0 + 1e-9, 0.5)
            ratio = np.interp(twa, vessel.polar_twa_deg, vessel.polar_ratio)
            beta = np.arange(181.0)
            vmg = ratio[None, :] * np.cos(np.radians(twa[None, :] - beta[:, None]))
            self._tables[key] = twa[np.argmax(vmg, axis=1)]
        return self._tables[key]

    def steer(self, pointer, wind_from, t_s, x_km, y_km, state, vessel):
        rel = wrap180(pointer - wind_from)
        side = _where(rel >= 0, 1.0, -1.0, like=t_s)
        tab = self.table(vessel)
        if _is_numpy(t_s):
            beta = np.clip(np.rint(np.nan_to_num(np.abs(rel))), 0, 180).astype(int)
            twa = tab[beta]
        else:
            torch = sys.modules["torch"]
            tt = torch.as_tensor(tab, dtype=t_s.dtype, device=t_s.device)
            beta = torch.clamp(torch.round(torch.nan_to_num(torch.abs(rel))), 0, 180).long()
            twa = tt[beta]
        return (wind_from + side * twa) % 360.0, state


class LineController(Controllers):
    """Line following on a pointer: the control law of Jaulin & Le Bars (2013,
    as ``baselines.routing.line_following_heading``), on the line along the pointer
    through the drone's position at the step boundary.

    With e the signed distance from the line (+ left of it, looking along the
    pointer) and r = ``corridor_km``: the wanted heading is the pointer turned
    back towards the line, ``pointer + (2 gamma_inf / pi) atan(e / r)``. If
    that heading, or (inside the corridor) the pointer itself, lies within
    the close-hauled angle of the wind, it beats close-hauled on tack q and
    **tacks only when it gets more than r off the line** (q = sign(e) once
    |e| > r: the tack that takes it back). The first beat starts on the tack
    nearer to the pointer. Unlike ``TackingController`` there is no timer, so
    a beat zig-zags in a corridor 2r wide around the line."""

    name = "line"

    def __init__(self, corridor_km: float = 2.5, gamma_inf_deg: float = 45.0,
                 margin_deg: float = 5.0):
        super().__init__(margin_deg)
        self.corridor_km, self.gamma_inf_deg = float(corridor_km), float(gamma_inf_deg)

    def settings(self) -> dict:
        return dict(super().settings(), corridor_km=self.corridor_km,
                    gamma_inf_deg=self.gamma_inf_deg)

    def start(self, t_s, x_km, y_km) -> dict:
        return dict(x0=x_km * 1.0, y0=y_km * 1.0, q=t_s * 0.0)   # q 0: no tack chosen yet

    def cross_track(self, pointer, x_km, y_km, state):
        """Signed distance (km) from the line, + left of it looking along the pointer."""
        xp = _xp(x_km)
        p = xp.deg2rad(pointer)
        ux, uy = xp.sin(p), xp.cos(p)                       # east, north
        return ux * (y_km - state["y0"]) - uy * (x_km - state["x0"])

    def steer(self, pointer, wind_from, t_s, x_km, y_km, state, vessel):
        xp = _xp(t_s)
        close, r = self.close_deg(vessel), self.corridor_km
        e = self.cross_track(pointer, x_km, y_km, state)
        q = state["q"]
        nearer = _where(wrap180(pointer - wind_from) >= 0, 1.0, -1.0, like=t_s)
        q = _where(q == 0, nearer, q, like=t_s)
        q = _where(abs(e) > r, _where(e > 0, 1.0, -1.0, like=t_s), q, like=t_s)
        # (2 gamma_inf / pi) atan(e / r): gamma_inf in degrees, the arctan in radians
        wanted = (pointer + 2.0 * self.gamma_inf_deg / np.pi * xp.arctan(e / r)) % 360.0
        beat = (abs(wrap180(wanted - wind_from)) < close) | (
            (abs(e) < r) & (abs(wrap180(pointer - wind_from)) < close))
        heading = _where(beat, (wind_from + q * close) % 360.0, wanted, like=t_s)
        return heading, dict(state, q=q)


#: the child classes by class name; ``make_navigation`` also takes their short ``name``
NAVIGATION: dict[str, type[Controllers]] = {
    c.__name__: c for c in (DirectController, TackingController, VMGController, LineController)}

#: the controller ``--naive_navigation`` without a name selects
DEFAULT_NAVIGATION = "TackingController"


def navigation_names() -> list[str]:
    return list(NAVIGATION)


def make_navigation(name: str) -> Controllers | None:
    """The controller for a class name (``TackingController``) or short name
    (``tacking``), case ignored; ``""`` or None gives None (headings held)."""
    if not name:
        return None
    key = name.strip().lower()
    for cls_name, cls in NAVIGATION.items():
        if key in (cls_name.lower(), cls.name):
            return cls()
    raise ValueError(f"unknown naive navigation controller {name!r}; choose from "
                     + ", ".join(f"{n} ({c.name})" for n, c in NAVIGATION.items()))
