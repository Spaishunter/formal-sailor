"""Vectorised copy of the engine's physics for many runs at once.

The Monte Carlo estimate of P_CD needs millions of short runs, which the
one-vessel ``Simulation`` (about 33 us per step) cannot do in reasonable time.
``BatchSim`` advances N particles together with numpy and follows the same
rules as ``engine.simulation`` (tested in ``tests/test_planner.py``):

- environment: nearest cell in space, linear in time, directions from
  components;
- vessel: speed polar with no-go cone, wave and swell drag, damage factor,
  first-order speed lag; the heading is held exactly (a heading autopilot that
  is already on course), or follows the wind when waiting; with ``steer`` the
  heading is a pointer that a navigation controller turns into a heading
  every step (``planners.rhplan.extensions.navigation``);
- damage: one Bernoulli roll per step with the vessel's hazard rate, including
  the beam-sea factor; none inside the base cell, where damage is repaired;
- waiting inside the base cell is moored (no drift), and a particle that
  sails into the base cell moors there for the rest of the run (harbour);
- a run stops when damage reaches 1, it leaves the map, or it enters a cell
  outside ``water`` (land or no marine data).

Only class attributes of the vessel are used. A vessel that overrides
``polar_speed``, ``wave_factor`` or ``hazard_rate`` needs a matching change here.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..utils.angles import bearing_deg, wrap180
from .environment import Environment
from .vessel import Vessel

ALIVE, DESTROYED, OUT_OF_BOUNDS, GROUNDED = 0, 1, 2, 3


@dataclass
class BatchResult:
    x_km: np.ndarray
    y_km: np.ndarray
    iy: np.ndarray
    ix: np.ndarray
    damage: np.ndarray
    status: np.ndarray        # ALIVE, DESTROYED, OUT_OF_BOUNDS, GROUNDED
    events: np.ndarray        # damage events during the run
    hazard_seen: np.ndarray   # a weather (not background) hazard was > 0 at some step
    hazard_int: np.ndarray | None = None          # expected damage events (incl. background)
    weather_hazard_int: np.ndarray | None = None  # the weather part alone
    bits: np.ndarray | None = None                # OR of ``cell_bits`` over the visited cells

    @property
    def lost(self) -> np.ndarray:
        return self.status != ALIVE


#: sub-cells per cell side of the land-margin raster
NEAR_LAND_SUB = 8


def near_land_raster(water: np.ndarray, cell_km: float, margin_km: float,
                     exempt: np.ndarray | None = None, sub: int = NEAR_LAND_SUB) -> np.ndarray:
    """bool [ny*sub, nx*sub]: sub-cells closer than ``margin_km`` to a cell that
    is not ``water`` (the land margin of the abstractions), False inside the
    ``exempt`` cells (bool [ny, nx], e.g. the base and checkpoints)."""
    from scipy.ndimage import distance_transform_edt
    fine = np.repeat(np.repeat(np.asarray(water, bool), sub, axis=0), sub, axis=1)
    step = cell_km / sub
    near = distance_transform_edt(fine, sampling=step) - step / 2 < margin_km
    near &= fine
    if exempt is not None:
        near &= ~np.repeat(np.repeat(np.asarray(exempt, bool), sub, axis=0), sub, axis=1)
    return near


class BatchSim:
    def __init__(self, env: Environment, vessel: type[Vessel], water: np.ndarray,
                 base_cell: tuple[int, int] | None = None, dt_s: float = 60.0):
        self.env, self.v, self.dt_s = env, vessel, float(dt_s)
        self.water = np.asarray(water, dtype=bool)
        self.base_cell = base_cell
        self.ny, self.nx = self.water.shape
        self._flat = {name: np.ascontiguousarray(getattr(env, name)).reshape(-1) for name in (
            "wind_speed", "wind_gusts", "wind_from_e", "wind_from_n", "wave_height",
            "wave_e", "wave_n", "swell_height", "swell_e", "swell_n", "current_u", "current_v")}

    def _cells(self, x, y, margin: float = 0.0):
        h, hy, c = self.env.half_extent_km, self.env.half_extent_y_km, self.env.cell_km
        e, ey = h - margin, hy - margin
        inside = (x >= -e) & (x <= e) & (y >= -ey) & (y <= ey)
        ix = np.clip(np.floor((x + h) / c).astype(int), 0, self.nx - 1)
        iy = np.clip(np.floor((y + hy) / c).astype(int), 0, self.ny - 1)
        return iy, ix, inside

    def _sample(self, t, iy, ix):
        ts = self.env.t_s
        i1 = np.clip(np.searchsorted(ts, t, side="right"), 1, ts.size - 1) if ts.size > 1 else np.zeros_like(iy)
        i0 = np.maximum(i1 - 1, 0)
        if ts.size > 1:
            w = np.clip((t - ts[i0]) / (ts[i1] - ts[i0]), 0.0, 1.0)
        else:
            w = np.zeros(t.shape)
        plane = self.ny * self.nx
        f0 = i0 * plane + iy * self.nx + ix
        f1 = i1 * plane + iy * self.nx + ix
        return {k: a[f0] * (1.0 - w) + a[f1] * w for k, a in self._flat.items()}

    def _target_speed(self, s, heading, damage):
        v = self.v
        wind_from = bearing_deg(s["wind_from_e"], s["wind_from_n"])
        twa = np.abs(wrap180(wind_from - heading))
        ratio = np.interp(twa, v.polar_twa_deg, v.polar_ratio)
        polar = np.minimum(v.max_speed_mps, ratio * s["wind_speed"])
        polar = np.where((twa < v.pointing_angle_deg) | (s["wind_speed"] <= 0), 0.0, polar)

        def drag(hgt, e, n, per_m):
            frm = np.degrees(np.arctan2(e, n))
            head = 0.5 + 0.5 * np.cos(np.radians(frm - heading))
            return per_m * np.nan_to_num(hgt) * (0.5 + 0.5 * head)

        loss = (drag(s["wave_height"], s["wave_e"], s["wave_n"], v.wave_drag_per_m)
                + drag(s["swell_height"], s["swell_e"], s["swell_n"], v.swell_drag_per_m))
        wave_f = np.maximum(v.min_wave_factor, 1.0 - loss)
        dmg_f = np.maximum(0.0, 1.0 - v.damage_speed_loss * np.minimum(damage, 1.0))
        return np.where(damage >= 1.0, 0.0, polar * wave_f * dmg_f)

    def _weather_hazard(self, s, heading):
        v = self.v
        gust_ex = np.maximum(0.0, s["wind_gusts"] - v.damage_gust_limit_mps)
        wave_ex = np.maximum(0.0, np.nan_to_num(s["wave_height"]) - v.damage_wave_limit_m)
        beam = 0.0
        if v.damage_beam_coeff:
            frm = np.degrees(np.arctan2(s["wave_e"], s["wave_n"]))
            beam = v.damage_beam_coeff * np.sin(np.radians(frm - heading)) ** 2
        return v.damage_gust_coeff * gust_ex ** 2 + v.damage_wave_coeff * (1.0 + beam) * wave_ex ** 2

    def run(self, t0_s, x0_km, y0_km, heading_deg, damage0, duration_s: float,
            rng: np.random.Generator | None, speed0=None, roll_damage: bool = True,
            cell_bits: np.ndarray | None = None, edge_margin_km: float = 0.0,
            land_margin_km: float = 0.0, margin_exempt: np.ndarray | None = None,
            steer=None) -> BatchResult:
        """Run N particles for ``duration_s``. ``heading_deg`` NaN means wait
        (point into the wind; moored in the base cell). ``speed0`` None starts
        each particle at its target speed (already under way).

        ``roll_damage=False`` keeps the damage at ``damage0`` (no rolls, so
        ``rng`` may be None) and instead integrates the hazard along each path:
        ``hazard_int`` is the expected number of damage events (the Poisson
        mean), ``weather_hazard_int`` its weather part (without the background
        rate). ``cell_bits`` (int [y, x]) is OR-ed over every cell a particle
        is in after each step (``bits``), e.g. to record checkpoint visits.
        ``edge_margin_km`` > 0 counts a particle as OUT_OF_BOUNDS once it comes
        that close to the map edge (a conservative geofence for abstractions).
        ``land_margin_km`` > 0 likewise counts a particle as GROUNDED once it
        comes that close to a cell that is not water, except inside the
        ``margin_exempt`` cells (bool [y, x]); see ``near_land_raster``.
        ``steer`` (a navigation controller: ``start(t_s, x_km, y_km) -> state``,
        ``steer(pointer, wind_from, t_s, x_km, y_km, state, vessel) -> (heading,
        state)``)
        makes ``heading_deg`` a pointer: every step the controller turns it
        into the heading from the wind at the particle (no import of the
        planners: any object with these two methods works)."""
        t = np.asarray(t0_s, dtype=float).copy()
        x = np.asarray(x0_km, dtype=float).copy()
        y = np.asarray(y0_km, dtype=float).copy()
        hd = np.asarray(heading_deg, dtype=float)
        wait = np.isnan(hd)
        damage = np.asarray(damage0, dtype=float).copy()
        n = x.size
        status = np.zeros(n, dtype=np.int8)
        events = np.zeros(n, dtype=np.int16)
        seen = np.zeros(n, dtype=bool)
        moored = np.zeros(n, dtype=bool)
        by, bx = self.base_cell if self.base_cell is not None else (-1, -1)
        alpha = 1.0 - np.exp(-self.dt_s / self.v.speed_time_constant_s)
        speed = None if speed0 is None else np.broadcast_to(np.asarray(speed0, float), (n,)).copy()
        n_steps = int(round(duration_s / self.dt_s))
        iy, ix, _ = self._cells(x, y)
        act = np.arange(n)
        lam = np.zeros(n) if not roll_damage else None
        lam_w = np.zeros(n) if not roll_damage else None
        near = None
        if land_margin_km > 0:
            near = near_land_raster(self.water, self.env.cell_km, land_margin_km, margin_exempt)
            sub, hx, hy = NEAR_LAND_SUB, self.env.half_extent_km, self.env.half_extent_y_km
        bits = None
        if cell_bits is not None:
            bits = np.asarray(cell_bits)[iy, ix].astype(np.int64)
        nav = steer.start(t.copy(), x.copy(), y.copy()) if steer is not None else None
        for _ in range(n_steps):
            if act.size == 0:
                break
            s = self._sample(t[act], iy[act], ix[act])
            wind_from = bearing_deg(s["wind_from_e"], s["wind_from_n"])
            if nav is None:
                heading = np.where(wait[act], wind_from, hd[act])
            else:
                h_nav, st = steer.steer(hd[act], wind_from, t[act], x[act], y[act],
                                        {k: a[act] for k, a in nav.items()}, self.v)
                for k, a in st.items():
                    nav[k][act] = a
                heading = np.where(wait[act], wind_from, h_nav)
            d = damage[act]
            target = self._target_speed(s, heading, d)
            if speed is None:
                speed = np.zeros(n)
                speed[act] = target
            sp = speed[act] + (target - speed[act]) * alpha
            in_base = (iy[act] == by) & (ix[act] == bx)
            held = in_base & (wait[act] | moored[act])
            sp = np.where(held, 0.0, sp)
            speed[act] = sp

            wh = self._weather_hazard(s, heading)
            seen[act] |= (wh > 0) & ~in_base
            if roll_damage:
                p = 1.0 - np.exp(-(self.v.damage_base_per_h + wh) * self.dt_s / 3600.0)
                hit = (rng.random(act.size) < p) & ~in_base
            else:
                hours = np.where(in_base, 0.0, self.dt_s / 3600.0)
                lam[act] += (self.v.damage_base_per_h + wh) * hours
                lam_w[act] += wh * hours
                hit = np.zeros(act.size, dtype=bool)
            d = np.where(in_base, 0.0, np.minimum(1.0, d + self.v.damage_per_event * hit))
            damage[act] = d
            events[act] += hit

            h = np.radians(heading)
            vx = np.where(held, 0.0, sp * np.sin(h) + s["current_u"])
            vy = np.where(held, 0.0, sp * np.cos(h) + s["current_v"])
            x[act] += vx * self.dt_s / 1000.0
            y[act] += vy * self.dt_s / 1000.0
            t[act] += self.dt_s
            cy, cx, inside = self._cells(x[act], y[act], edge_margin_km)
            iy[act], ix[act] = cy, cx
            if bits is not None:
                bits[act] |= np.where(inside, cell_bits[cy, cx], 0)
            entered = ~in_base & (cy == by) & (cx == bx)       # harbour: moor on entry
            moored[act] |= entered
            speed[act] = np.where(entered, 0.0, speed[act])
            ground = ~self.water[cy, cx]
            if near is not None:
                fy = np.clip(np.floor((y[act] + hy) / self.env.cell_km * sub).astype(int), 0, near.shape[0] - 1)
                fx = np.clip(np.floor((x[act] + hx) / self.env.cell_km * sub).astype(int), 0, near.shape[1] - 1)
                ground |= near[fy, fx]
            st = np.where(d >= 1.0, DESTROYED,
                          np.where(~inside, OUT_OF_BOUNDS,
                                   np.where(ground, GROUNDED, ALIVE)))
            status[act] = st
            act = act[st == ALIVE]
        return BatchResult(x, y, iy, ix, damage, status, events, seen, lam, lam_w, bits)
