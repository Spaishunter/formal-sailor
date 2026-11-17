"""GPU copy of ``BatchSim`` (PyTorch: Apple MPS, CUDA, or CPU).

Building a window MDP (``rhplan.abstraction``) is about a million rollouts of
one step each, every day of a mission. ``TorchBatchSim.run`` does the same as
``BatchSim.run(roll_damage=False)`` -- motion with the hazard integrated along
each path, visited-cell bits, the edge margin -- with every particle on the
device at once. It is the third copy of the engine physics (``engine``,
``planner.batch``, here): change one, change all, and keep
``test_torch_batch_matches_numpy`` passing.

Differences to ``BatchSim``: stopped particles stay in the arrays (masked)
instead of being dropped, and on MPS everything is float32 (Metal has no
float64), so positions and hazards agree with the numpy version to about 1e-5
relative, not bit for bit. Times are taken relative to the first map step, so
float32 keeps sub-second resolution for a forecast of a few days.

PyTorch is optional (``pip install -e ".[gpu]"``); ``available()`` tells
whether it can be imported, ``resolve_device("auto")`` picks CUDA, then MPS,
then CPU.
"""

from __future__ import annotations

import numpy as np

from ..engine.environment import Environment
from ..engine.vessel import Vessel
from .batch import (ALIVE, DESTROYED, GROUNDED, NEAR_LAND_SUB, OUT_OF_BOUNDS, BatchResult,
                    near_land_raster)

_FIELDS = ("wind_speed", "wind_gusts", "wind_from_e", "wind_from_n", "wave_height",
           "wave_e", "wave_n", "swell_height", "swell_e", "swell_n", "current_u", "current_v")


def available() -> bool:
    try:
        import torch  # noqa: F401
        return True
    except ImportError:
        return False


def default_device() -> str:
    """'auto' when PyTorch is installed and a GPU (CUDA or MPS) is present, else 'numpy'."""
    if not available():
        return "numpy"
    return "auto" if resolve_device("auto") != "cpu" else "numpy"


def resolve_device(device: str = "auto") -> str:
    """'auto' -> 'cuda' if available, else 'mps', else 'cpu'."""
    import torch
    if device != "auto":
        return device
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class TorchBatchSim:
    def __init__(self, env: Environment, vessel: type[Vessel], water: np.ndarray,
                 base_cell: tuple[int, int] | None = None, dt_s: float = 60.0,
                 device: str = "auto", dtype=None):
        import torch
        self.torch = torch
        self.device = torch.device(resolve_device(device))
        self.dtype = dtype or (torch.float32 if self.device.type == "mps" else torch.float64)
        self.env, self.v, self.dt_s = env, vessel, float(dt_s)
        self.ny, self.nx = np.asarray(water).shape
        self.base_cell = base_cell
        f = lambda a: torch.as_tensor(np.ascontiguousarray(a), dtype=self.dtype, device=self.device)  # noqa: E731
        stack = np.stack([np.asarray(getattr(env, n), dtype=float).reshape(-1) for n in _FIELDS])
        self.A = f(stack)                                        # [12, T * ny * nx]
        self.ts = f(env.t_s)
        self.water = torch.as_tensor(np.asarray(water, bool).reshape(-1), device=self.device)
        self.polar_x = f(np.asarray(vessel.polar_twa_deg, float))
        self.polar_y = f(np.asarray(vessel.polar_ratio, float))

    # --- pieces mirroring BatchSim ------------------------------------------------------
    def _cells(self, x, y, margin: float):
        torch = self.torch
        h, c = self.env.half_extent_km, self.env.cell_km
        e = h - margin
        inside = (x >= -e) & (x <= e) & (y >= -e) & (y <= e)
        ix = torch.clamp(torch.floor((x + h) / c).long(), 0, self.nx - 1)
        iy = torch.clamp(torch.floor((y + h) / c).long(), 0, self.ny - 1)
        return iy, ix, inside

    def _sample(self, t, iy, ix):
        torch = self.torch
        ts = self.ts
        T = ts.numel()
        if T > 1:
            i1 = torch.clamp(torch.searchsorted(ts, t.contiguous(), right=True), 1, T - 1)
            i0 = i1 - 1
            w = torch.clamp((t - ts[i0]) / (ts[i1] - ts[i0]), 0.0, 1.0)
        else:
            i0 = i1 = torch.zeros_like(iy)
            w = torch.zeros_like(t)
        plane = self.ny * self.nx
        cell = iy * self.nx + ix
        a0 = self.A[:, i0 * plane + cell]
        a1 = self.A[:, i1 * plane + cell]
        return dict(zip(_FIELDS, a0 * (1.0 - w) + a1 * w))

    def _interp_polar(self, twa):
        torch = self.torch
        xp, fp = self.polar_x, self.polar_y
        k = torch.clamp((twa.unsqueeze(1) >= xp).sum(1), 1, xp.numel() - 1)
        x0, x1, y0, y1 = xp[k - 1], xp[k], fp[k - 1], fp[k]
        w = torch.clamp((twa - x0) / (x1 - x0), 0.0, 1.0)
        return y0 + (y1 - y0) * w

    def _target_speed(self, s, heading, damage):
        torch, v = self.torch, self.v
        wind_from = torch.rad2deg(torch.atan2(s["wind_from_e"], s["wind_from_n"])) % 360.0
        twa = torch.abs((wind_from - heading + 180.0) % 360.0 - 180.0)
        polar = torch.clamp(self._interp_polar(twa) * s["wind_speed"], max=v.max_speed_mps)
        polar = torch.where((twa < v.pointing_angle_deg) | (s["wind_speed"] <= 0),
                            torch.zeros_like(polar), polar)

        def drag(hgt, e, n, per_m):
            frm = torch.rad2deg(torch.atan2(e, n))
            head = 0.5 + 0.5 * torch.cos(torch.deg2rad(frm - heading))
            return per_m * torch.nan_to_num(hgt) * (0.5 + 0.5 * head)

        loss = (drag(s["wave_height"], s["wave_e"], s["wave_n"], v.wave_drag_per_m)
                + drag(s["swell_height"], s["swell_e"], s["swell_n"], v.swell_drag_per_m))
        wave_f = torch.clamp(1.0 - loss, min=v.min_wave_factor)
        dmg_f = torch.clamp(1.0 - v.damage_speed_loss * torch.clamp(damage, max=1.0), min=0.0)
        out = polar * wave_f * dmg_f
        return torch.where(damage >= 1.0, torch.zeros_like(out), out)

    def _weather_hazard(self, s, heading):
        torch, v = self.torch, self.v
        gust_ex = torch.clamp(s["wind_gusts"] - v.damage_gust_limit_mps, min=0.0)
        wave_ex = torch.clamp(torch.nan_to_num(s["wave_height"]) - v.damage_wave_limit_m, min=0.0)
        beam = 0.0
        if v.damage_beam_coeff:
            frm = torch.rad2deg(torch.atan2(s["wave_e"], s["wave_n"]))
            beam = v.damage_beam_coeff * torch.sin(torch.deg2rad(frm - heading)) ** 2
        return v.damage_gust_coeff * gust_ex ** 2 + v.damage_wave_coeff * (1.0 + beam) * wave_ex ** 2

    # --- the run --------------------------------------------------------------------------
    def run(self, t0_s, x0_km, y0_km, heading_deg, damage0, duration_s: float, rng=None,
            speed0=None, roll_damage: bool = False, cell_bits: np.ndarray | None = None,
            edge_margin_km: float = 0.0, land_margin_km: float = 0.0,
            margin_exempt: np.ndarray | None = None) -> BatchResult:
        """Same arguments and result as ``BatchSim.run``; only
        ``roll_damage=False`` (hazard integration) is implemented."""
        if roll_damage:
            raise NotImplementedError("TorchBatchSim integrates the hazard; use BatchSim for rolls")
        torch = self.torch
        f = lambda a: torch.tensor(np.array(a, dtype=float), dtype=self.dtype, device=self.device)  # noqa: E731
        n = np.asarray(x0_km).size
        t = f(np.broadcast_to(t0_s, (n,)))
        x, y = f(x0_km).clone(), f(y0_km).clone()
        hd = f(heading_deg)
        wait = torch.isnan(hd)
        hd = torch.nan_to_num(hd)
        damage = f(np.broadcast_to(damage0, (n,))).clone()
        zeros = torch.zeros(n, dtype=self.dtype, device=self.device)
        lam, lam_w = zeros.clone(), zeros.clone()
        status = torch.full((n,), ALIVE, dtype=torch.int8, device=self.device)
        alive = torch.ones(n, dtype=torch.bool, device=self.device)
        seen = torch.zeros(n, dtype=torch.bool, device=self.device)
        moored = torch.zeros(n, dtype=torch.bool, device=self.device)
        by, bx = self.base_cell if self.base_cell is not None else (-1, -1)
        alpha = 1.0 - np.exp(-self.dt_s / self.v.speed_time_constant_s)
        iy, ix, _ = self._cells(x, y, 0.0)
        bits = None
        if cell_bits is not None:
            cb = torch.as_tensor(np.asarray(cell_bits, np.int64).reshape(-1), device=self.device)
            bits = cb[iy * self.nx + ix]
        speed = None if speed0 is None else f(np.broadcast_to(speed0, (n,))).clone()
        dt_h = self.dt_s / 3600.0
        near = None
        if land_margin_km > 0:
            nr = near_land_raster(np.asarray(self.water.cpu()).reshape(self.ny, self.nx),
                                  self.env.cell_km, land_margin_km, margin_exempt)
            near = torch.as_tensor(nr.reshape(-1), device=self.device)
            sub, hx, nfx = NEAR_LAND_SUB, self.env.half_extent_km, nr.shape[1]
        for _ in range(int(round(duration_s / self.dt_s))):
            s = self._sample(t, iy, ix)
            wind_from = torch.rad2deg(torch.atan2(s["wind_from_e"], s["wind_from_n"])) % 360.0
            heading = torch.where(wait, wind_from, hd)
            target = self._target_speed(s, heading, damage)
            if speed is None:
                speed = target.clone()
            sp = speed + (target - speed) * alpha
            in_base = (iy == by) & (ix == bx)
            held = in_base & (wait | moored)
            sp = torch.where(held, zeros, sp)
            speed = torch.where(alive, sp, speed)
            wh = self._weather_hazard(s, heading)
            seen |= (wh > 0) & ~in_base & alive
            count = alive & ~in_base
            lam = torch.where(count, lam + (self.v.damage_base_per_h + wh) * dt_h, lam)
            lam_w = torch.where(count, lam_w + wh * dt_h, lam_w)
            damage = torch.where(in_base & alive, zeros, damage)
            h = torch.deg2rad(heading)
            vx = torch.where(held, zeros, sp * torch.sin(h) + s["current_u"])
            vy = torch.where(held, zeros, sp * torch.cos(h) + s["current_v"])
            # where(), not a multiplication by alive: NaN (land) * 0 is still NaN
            x = torch.where(alive, x + vx * self.dt_s / 1000.0, x)
            y = torch.where(alive, y + vy * self.dt_s / 1000.0, y)
            t = torch.where(alive, t + self.dt_s, t)
            cy, cx, inside = self._cells(x, y, edge_margin_km)
            iy = torch.where(alive, cy, iy)
            ix = torch.where(alive, cx, ix)
            if bits is not None:
                bits = bits | torch.where(alive & inside, cb[cy * self.nx + cx], torch.zeros_like(bits))
            entered = alive & ~in_base & (cy == by) & (cx == bx)
            moored |= entered
            speed = torch.where(entered, zeros, speed)
            ground = ~self.water[cy * self.nx + cx]
            if near is not None:
                fy = torch.clamp(torch.floor((y + hx) / self.env.cell_km * sub).long(), 0, self.ny * sub - 1)
                fx = torch.clamp(torch.floor((x + hx) / self.env.cell_km * sub).long(), 0, nfx - 1)
                ground = ground | near[fy * nfx + fx]
            st = torch.where(damage >= 1.0, DESTROYED,
                             torch.where(~inside, OUT_OF_BOUNDS,
                                         torch.where(ground, GROUNDED, ALIVE)))
            status = torch.where(alive, st.to(torch.int8), status)
            alive = status == ALIVE
            if not bool(alive.any()):
                break
        cpu = lambda a: a.detach().cpu().numpy()  # noqa: E731
        return BatchResult(cpu(x).astype(float), cpu(y).astype(float), cpu(iy), cpu(ix),
                           cpu(damage).astype(float), cpu(status), np.zeros(n, np.int16), cpu(seen),
                           cpu(lam).astype(float), cpu(lam_w).astype(float),
                           None if bits is None else cpu(bits))
