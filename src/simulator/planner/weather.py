"""Regional weather states and the weather Markov chain P_W.

Each hour of a map gets a level (calm, building, storm) from the map-wide
maximum gusts and wave height, as in the proposal. Optionally
(``wind_sectors`` > 1) the state also holds the sector of the map-mean wind
direction, so the policy knows roughly where the wind comes from and the chain
keeps its persistence. Weather state index: ``w = level * sectors + sector``.

P_W counts state-to-state transitions at the MDP step. ``chain_weather``
builds a map whose weather follows the fitted chain by stitching together
blocks of training data (evaluation level b).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import xarray as xr

from ..engine.environment import Environment
from .scenario import WeatherThresholds

LEVELS = ("calm", "building", "storm")
CALM, BUILDING, STORM = 0, 1, 2
_SECTOR_NAMES = {1: ("",), 2: ("N", "S"), 4: ("N", "E", "S", "W"),
                 8: ("N", "NE", "E", "SE", "S", "SW", "W", "NW")}


@dataclass(frozen=True)
class WeatherSpace:
    sectors: int = 1

    @property
    def n(self) -> int:
        return 3 * self.sectors

    def level(self, w) -> np.ndarray | int:
        return np.asarray(w) // self.sectors if not isinstance(w, int) else w // self.sectors

    def name(self, w: int) -> str:
        lv = LEVELS[w // self.sectors]
        if self.sectors == 1:
            return lv
        names = _SECTOR_NAMES.get(self.sectors) or tuple(str(i) for i in range(self.sectors))
        return f"{lv}, wind from {names[w % self.sectors]}"


def regional_levels(env: Environment, water: np.ndarray, th: WeatherThresholds) -> np.ndarray:
    """Level per hour (int [time]) from the maximum over the water cells."""
    gust = np.nanmax(env.wind_gusts[:, water], axis=1)
    wave = np.nanmax(env.wave_height[:, water], axis=1)
    lvl = np.zeros(gust.shape, dtype=np.int8)
    lvl[(gust >= th.building_gust_mps) | (wave >= th.building_wave_m)] = BUILDING
    lvl[(gust >= th.storm_gust_mps) | (wave >= th.storm_wave_m)] = STORM
    return lvl


def regional_sectors(env: Environment, water: np.ndarray, sectors: int) -> np.ndarray:
    """Sector of the map-mean wind direction (where it comes from), int [time]."""
    if sectors == 1:
        return np.zeros(env.times.size, dtype=np.int8)
    e = np.nanmean(env.wind_from_e[:, water], axis=1)
    n = np.nanmean(env.wind_from_n[:, water], axis=1)
    frm = np.degrees(np.arctan2(e, n)) % 360.0
    width = 360.0 / sectors
    return (((frm + width / 2) % 360.0) // width).astype(np.int8)


def weather_states(env: Environment, water: np.ndarray, th: WeatherThresholds,
                   space: WeatherSpace) -> np.ndarray:
    """Weather state per hour: level * sectors + sector."""
    lv = regional_levels(env, water, th).astype(int)
    return (lv * space.sectors + regional_sectors(env, water, space.sectors)).astype(np.int16)


def period_mask(env: Environment, period: tuple[str, str]) -> np.ndarray:
    """bool [time]: hours within an inclusive ISO date range ("" = open end)."""
    start, end = period
    m = np.ones(env.times.size, dtype=bool)
    if start:
        m &= env.times >= np.datetime64(start, "ns")
    if end:
        m &= env.times < np.datetime64(end, "ns") + np.timedelta64(1, "D")
    return m


@dataclass
class WeatherChain:
    P: np.ndarray            # [n, n] row-stochastic, P[w, w'] at lag `lag_h`
    counts: np.ndarray       # [n, n] transition counts
    lag_h: int
    occupancy: np.ndarray    # [n] share of training hours per state
    space: WeatherSpace = WeatherSpace()

    def observed(self) -> np.ndarray:
        return self.counts.sum(axis=1) > 0

    def sample_path(self, w0: int, n_steps: int, rng: np.random.Generator) -> np.ndarray:
        path = np.empty(n_steps + 1, dtype=int)
        path[0] = w0
        n = self.P.shape[0]
        for i in range(n_steps):
            path[i + 1] = rng.choice(n, p=self.P[path[i]])
        return path


def fit_chain(states: np.ndarray, mask: np.ndarray, lag_h: int,
              space: WeatherSpace = WeatherSpace()) -> WeatherChain:
    """Count transitions h -> h+lag where both hours are in ``mask``.

    A state with no observed transitions uses the pooled counts of all states
    of its level (other wind sectors); if the level has none either, it keeps
    P[w, w] = 1 (it is then never reached, since no counts lead into it).
    """
    n = space.n
    counts = np.zeros((n, n))
    if lag_h < states.size:
        idx = np.flatnonzero(mask[:-lag_h] & mask[lag_h:])
        np.add.at(counts, (states[idx], states[idx + lag_h]), 1)
    P = np.eye(n)
    rows = counts.sum(axis=1)
    P[rows > 0] = counts[rows > 0] / rows[rows > 0, None]
    lv = np.arange(n) // space.sectors
    for w in np.flatnonzero(rows == 0):
        pooled = counts[lv == lv[w]].sum(axis=0)
        if pooled.sum() > 0:
            P[w] = pooled / pooled.sum()
    occ = np.bincount(states[mask], minlength=n)[:n] / max(1, int(mask.sum()))
    return WeatherChain(P, counts, lag_h, occ, space)


def block_starts(states: np.ndarray, mask: np.ndarray, length_h: int, n: int) -> list[np.ndarray]:
    """Per state, the hours h in that state where h..h+length_h is all in ``mask``."""
    size = states.size
    ok = np.zeros(size, dtype=bool)
    if length_h < size:
        run = np.convolve(mask.astype(int), np.ones(length_h + 1, dtype=int), "valid") == length_h + 1
        ok[: run.size] = run
    return [np.flatnonzero(ok & (states == w)) for w in range(n)]


def chain_weather(ds: xr.Dataset, states: np.ndarray, mask: np.ndarray, chain: WeatherChain,
                  w0: int, n_steps: int, rng: np.random.Generator) -> tuple[xr.Dataset, np.ndarray]:
    """A map of ``n_steps`` MDP steps whose state sequence follows the chain.

    Each step copies a random block of ``lag_h`` training hours that starts in
    the sampled state. Blocks are joined without smoothing, so the weather can
    jump at step boundaries. Returns the dataset and the sampled state path.
    """
    lag = chain.lag_h
    starts = block_starts(states, mask, lag, chain.P.shape[0])
    pool = np.concatenate(starts)
    path = chain.sample_path(w0, n_steps, rng)

    def pick(w: int) -> int:
        return int(rng.choice(starts[w] if starts[w].size else pool))

    idx: list[int] = []
    for w in path[:-1]:
        h = pick(w)
        idx.extend(range(h, h + lag))
    idx.append(pick(path[-1]))
    out = ds.isel(time=np.asarray(idx))
    times = ds.time.values[0] + np.arange(len(idx)) * np.timedelta64(1, "h")
    out = out.assign_coords(time=times)
    out.attrs = dict(ds.attrs, title="weather sampled from the fitted chain")
    return out, path
