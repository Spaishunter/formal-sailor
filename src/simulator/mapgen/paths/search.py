"""The expected best path on a map: the fastest route on the TRUE weather that
never enters damaging conditions (``best_path``), the fastest within a loss
bound (``risk_path``, ``risk_paths``), or the best for someone who plans on a
forecast and learns the truth on the way (``informed_path``). The search runs on
a half-cell lattice of 32 directions with the engine's own polar, current and
hazard model; ``paths.playback`` sails a path in the engine.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

import numpy as np

from ...engine.environment import Environment
from ...engine.saildrone import Saildrone
from ...engine.vessel import Vessel
from ...utils.angles import bearing_deg
from ...utils.navigation import crab_heading

#: 32 directions on the half-cell lattice
MOVES = tuple((dy, dx) for dy in range(-3, 4) for dx in range(-3, 4)
              if math.gcd(dy, dx) == 1)
BIN_S = 1800.0                  # edge times are cached per half hour


@dataclass
class BestPath:
    xy: np.ndarray              # [n, 2] km
    hours: np.ndarray           # [n] hours after the departure time
    wait_h: float               # time spent in harbour first
    hold: tuple[int, float] | None = None     # back in harbour at point i, held until this hour
    events: float = 0.0         # expected damage events on the way (``risk_path``)

    @property
    def total_h(self) -> float:
        return float(self.hours[-1])


class _Lattice:
    """Nodes every half cell (cell centres included); moves keep ``margin_km`` of water."""

    def __init__(self, env: Environment, vessel: Vessel, margin_km: float, hazard_max: float,
                 frozen_s: float | None = None):
        self.env, self.vessel, self.hazard_max = env, vessel, hazard_max
        self.frozen_s = frozen_s        # weather of this time for every move (static weather)
        self.step = env.cell_km / 2
        self.n = 2 * env.x_km.size - 1
        self.margin = margin_km
        self._clear: dict = {}
        self._dur: dict = {}
        self._bad: dict = {}

    def damaging(self, t_s: float, x: float, y: float) -> bool:
        """Whether the gusts at (x, y) alone exceed ``hazard_max`` (the keep-away check
        beside a move; a cached grid per time step, much cheaper than ``env.sample``)."""
        env, v = self.env, self.vessel
        ti = env.time_index(t_s)
        if ti not in self._bad:
            self._bad[ti] = v.hazard_grid(env.wind_gusts[ti], base=False) > self.hazard_max
        h, hy = env.half_extent_km, env.half_extent_y_km
        ix, iy = int((x + h) // env.cell_km), int((y + hy) // env.cell_km)
        nx, ny = env.x_km.size, env.y_km.size
        return bool(self._bad[ti][min(max(iy, 0), ny - 1), min(max(ix, 0), nx - 1)])

    def xy(self, node):
        return (float(self.env.x_km[0]) + node[1] * self.step, float(self.env.y_km[0]) + node[0] * self.step)

    def node(self, x, y):
        return (round((y - float(self.env.y_km[0])) / self.step), round((x - float(self.env.x_km[0])) / self.step))

    def clear(self, node, m) -> bool:
        k = (node, m)
        if k not in self._clear:
            x, y = self.xy(node)
            dy, dx = MOVES[m]
            d = math.hypot(dy, dx)
            ok = True
            for f in np.linspace(0.0, 1.0, 7):
                for o in (-self.margin, 0.0, self.margin):
                    px, py = x + f * dx * self.step + o * dy / d, y + f * dy * self.step - o * dx / d
                    iy, ix, inside = self.env.cell_of(px, py)
                    ok = ok and inside and not self.env.land[iy, ix]
            self._clear[k] = ok
        return self._clear[k]

    def edge(self, node, m, t_s: float) -> tuple[float, float]:
        """(seconds, expected damage events) to sail move ``m`` from ``node`` at ``t_s``;
        inf seconds if impossible or dangerous."""
        b = int((t_s if self.frozen_s is None else self.frozen_s) // BIN_S)
        k = (node, m, b)
        if k not in self._dur:
            x, y = self.xy(node)
            dy, dx = MOVES[m]
            course = float(bearing_deg(dx, dy))
            t, leg = (b + 0.5) * BIN_S, math.hypot(dy, dx) * self.step * 1000.0 / 3
            total = events = 0.0
            d = math.hypot(dy, dx)
            for f in (1 / 6, 1 / 2, 5 / 6):
                px, py = x + f * dx * self.step, y + f * dy * self.step
                s = self.env.sample(t + total, px, py)
                h, sog = crab_heading(self.vessel, s, course)
                rate = self.vessel.hazard_rate(s, h)
                if (sog < 0.05 or rate > self.hazard_max
                        or any(self.damaging(t + total, px + o * dy / d, py - o * dx / d) for o in (-2.5, 2.5))):
                    total = math.inf
                    break
                total += leg / sog
                events += rate * leg / sog / 3600.0
            self._dur[k] = (total, events)
        return self._dur[k]

    def duration(self, node, m, t_s: float) -> float:
        """Seconds to sail move ``m`` from ``node`` at ``t_s``; inf if impossible or dangerous."""
        return self.edge(node, m, t_s)[0]


def _leg(g: _Lattice, src, t0: float, goal, radius_km: float, t_end: float):
    """Earliest arrival from ``src`` at ``t0`` within ``radius_km`` of ``goal``."""
    best, pred, done, heap = {src: t0}, {}, set(), [(t0, src)]
    while heap:
        t, c = heapq.heappop(heap)
        if c in done:
            continue
        done.add(c)
        x, y = g.xy(c)
        if math.hypot(x - goal[0], y - goal[1]) <= max(radius_km, 0.6 * g.step):
            path = [c]
            while path[-1] in pred:
                path.append(pred[path[-1]])
            return [(p, best[p]) for p in path[::-1]]
        for m, (dy, dx) in enumerate(MOVES):
            n = (c[0] + dy, c[1] + dx)
            if not (0 <= n[0] < g.n and 0 <= n[1] < g.n) or n in done or not g.clear(c, m):
                continue
            a = t + g.duration(c, m, t)
            if a < best.get(n, math.inf) and a <= t_end:
                best[n], pred[n] = a, c
                heapq.heappush(heap, (a, n))
    return None


def _risk_leg(g: _Lattice, src, t0: float, ev0: float, goal, radius_km: float, t_end: float, lam_h: float):
    """Cheapest route from ``src`` (at ``t0`` with ``ev0`` expected events so far) to within
    ``radius_km`` of ``goal``, cost = hours + ``lam_h`` x expected damage events.
    Returns [(node, t_s, events)]."""
    best, pred, done = {src: (0.0, t0, ev0)}, {}, set()
    heap = [(0.0, src)]
    while heap:
        c_cost, c = heapq.heappop(heap)
        if c in done:
            continue
        done.add(c)
        _, t, ev = best[c]
        x, y = g.xy(c)
        if math.hypot(x - goal[0], y - goal[1]) <= max(radius_km, 0.6 * g.step):
            path = [c]
            while path[-1] in pred:
                path.append(pred[path[-1]])
            return [(p, best[p][1], best[p][2]) for p in path[::-1]]
        for m, (dy, dx) in enumerate(MOVES):
            n = (c[0] + dy, c[1] + dx)
            if not (0 <= n[0] < g.n and 0 <= n[1] < g.n) or n in done or not g.clear(c, m):
                continue
            dt, de = g.edge(c, m, t)
            a = t + dt
            cost = c_cost + dt / 3600.0 + lam_h * de
            if a <= t_end and cost < best.get(n, (math.inf,))[0]:
                best[n], pred[n] = (cost, a, ev + de), c
                heapq.heappush(heap, (cost, n))
    return None


def p_lost(events: float, vessel: Vessel | None = None) -> float:
    """Probability that a Poisson number of damage events with this mean loses the vessel."""
    k = math.ceil(1.0 / (vessel or Saildrone()).damage_per_event - 1e-9)
    return 1.0 - math.exp(-events) * sum(events ** j / math.factorial(j) for j in range(k))


def risk_paths(env: Environment, base, checkpoints, start, limit_h: float, radius_km: float = 0.0,
               deltas=(0.05,), margin_km: float = 1.5, vessel: Vessel | None = None,
               iterations: int = 10, static: bool = False) -> list[BestPath | None]:
    """Per loss bound in ``deltas``: the fastest route on the true weather whose expected
    damage events lose the vessel with probability at most that bound (Poisson; ``p_lost``),
    i.e. the route that trades risk for time as far as the bound allows.

    A Lagrangian search, cost = hours + lambda x expected events, with lambda bisected per
    bound; the searches share one lattice. It finds the routes on the convex hull of the
    time-risk front, so a route between two hull points can be missed. The paths keep their
    expected ``events`` (damage slows the vessel, which the search ignores). ``static``: the
    weather does not change during the mission, so every move is evaluated once, at the
    departure (much faster). None where no route fits within ``limit_h``."""
    v = vessel or Saildrone()
    t0 = env.seconds_since_start(start)
    g = _Lattice(env, v, margin_km, math.inf, frozen_s=t0 if static else None)
    t_end = min(t0 + limit_h * 3600.0, env.duration_s)
    memo: dict[float, BestPath | None] = {}

    def search(lam_h):
        if lam_h in memo:
            return memo[lam_h]
        node, t, ev, pts = g.node(*base), t0, 0.0, []
        for cp in checkpoints:
            leg = _risk_leg(g, node, t, ev, cp, radius_km, t_end, lam_h)
            if leg is None:
                memo[lam_h] = None
                return None
            pts += leg if not pts else leg[1:]
            node, t, ev = leg[-1]
        memo[lam_h] = BestPath(np.array([g.xy(p) for p, _, _ in pts]),
                               np.array([(q - t0) / 3600.0 for _, q, _ in pts]), 0.0, events=float(ev))
        return memo[lam_h]

    def keeps(p, delta):
        return p is not None and p_lost(p.events, v) <= delta

    out = []
    for delta in deltas:
        fast = search(0.0)
        if fast is None or keeps(fast, delta):
            out.append(fast)
            continue
        lo, hi, best = 0.0, 1.0, None
        while best is None and hi < 1e5:          # a lambda whose route keeps the bound
            if keeps(search(hi), delta):
                best = search(hi)
            else:
                lo, hi = hi, hi * 10.0
        for _ in range(iterations if best is not None else 0):
            mid = math.sqrt(max(lo, 1e-3) * hi)
            p = search(mid)
            if keeps(p, delta):
                hi, best = mid, (p if p.total_h < best.total_h else best)
            else:
                lo = mid
        out.append(best)
    return out


def risk_path(env: Environment, base, checkpoints, start, limit_h: float, radius_km: float = 0.0,
              delta: float = 0.05, **kw) -> BestPath | None:
    """The fastest route within the loss bound ``delta`` (``risk_paths`` with one bound)."""
    return risk_paths(env, base, checkpoints, start, limit_h, radius_km, (delta,), **kw)[0]


def best_path(env: Environment, base, checkpoints, start, limit_h: float, radius_km: float = 0.0,
              max_wait_h: float = 0.0, wait_step_h: float = 1.0, hazard_max: float = 0.02,
              margin_km: float = 1.5, vessel: Vessel | None = None) -> BestPath | None:
    """Fastest route from ``base`` through ``checkpoints`` (km, in order) on the true
    weather, leaving at ``start`` or up to ``max_wait_h`` later, that nowhere has more
    than ``hazard_max`` damage events per hour. None if there is none within ``limit_h``.

    The legs are searched one after the other, each for the earliest arrival."""
    g = _Lattice(env, vessel or Saildrone(), margin_km, hazard_max)
    t0 = env.seconds_since_start(start)
    t_end = min(t0 + limit_h * 3600.0, env.duration_s)
    best = None
    for w in np.arange(0.0, max_wait_h + 1e-9, wait_step_h):
        if best is not None and w >= best.total_h:
            break
        node, t, pts = g.node(*base), t0 + w * 3600.0, []
        for cp in checkpoints:
            leg = _leg(g, node, t, cp, radius_km, t_end)
            if leg is None:
                pts = None
                break
            pts += leg if not pts else leg[1:]
            node, t = leg[-1]
        if pts and (best is None or (t - t0) / 3600.0 < best.total_h - 1e-6):
            best = BestPath(np.array([g.xy(p) for p, _ in pts]),
                            np.array([(q - t0) / 3600.0 for _, q in pts]), float(w))
    return best


def informed_path(truth: Environment, belief: Environment, learn_h: float, base, checkpoints, start,
                  limit_h: float, radius_km: float = 0.0) -> BestPath | None:
    """The best path for someone who plans on ``belief`` (the forecast at departure) and
    learns the true weather ``learn_h`` hours later: from there either on to the (single)
    checkpoint, or back to harbour, wait, and out again, whichever arrives first."""
    p = best_path(belief, base, checkpoints, start, limit_h, radius_km)
    if p is None or p.total_h <= learn_h:
        return p
    g = _Lattice(truth, Saildrone(), 1.5, 0.02)
    t0 = truth.seconds_since_start(start)
    t_end = min(t0 + limit_h * 3600.0, truth.duration_s)
    i = int(np.searchsorted(p.hours, learn_h))                   # the first point after the news
    src, t, goal = g.node(*p.xy[i]), t0 + p.hours[i] * 3600.0, checkpoints[-1]
    head = [(g.node(*q), t0 + h * 3600.0) for q, h in zip(p.xy[:i], p.hours[:i])]
    best, hold = None, None
    on = _leg(g, src, t, goal, radius_km, t_end)
    if on:
        best = head + on
    back = _leg(g, src, t, base, 0.0, t_end)
    if back:
        t_home, worse = back[-1][1], 0
        for w in np.arange(0.0, (t_end - t_home) / 3600.0, 2.0):
            if hold and worse >= 2:                   # leaving even later no longer helps
                break
            leave = t_home + w * 3600.0
            if best is not None and leave >= best[-1][1]:
                break
            again = _leg(g, back[-1][0], leave, goal, radius_km, t_end)
            if again and (best is None or again[-1][1] < best[-1][1] - 1.0):
                best = head + back + again[1:]
                hold, worse = (len(head) + len(back) - 1, float((leave - t0) / 3600.0)), 0
            else:
                worse += 1
    if best is None:
        return None
    return BestPath(np.array([g.xy(n) for n, _ in best]), np.array([(q - t0) / 3600.0 for _, q in best]), 0.0, hold)
