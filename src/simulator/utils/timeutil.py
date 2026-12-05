"""Time helpers on a map's hourly time axis (UTC, see ``conventions.md``)."""

from __future__ import annotations

import numpy as np


def period_mask(times: np.ndarray, period: tuple[str, str]) -> np.ndarray:
    """bool [time]: hours within an inclusive ISO date range ("" = open end)."""
    start, end = period
    m = np.ones(times.size, dtype=bool)
    if start:
        m &= times >= np.datetime64(start, "ns")
    if end:
        m &= times < np.datetime64(end, "ns") + np.timedelta64(1, "D")
    return m


def minute_str(t) -> str:
    """``t`` (any ``datetime64`` or ISO string) to the minute, e.g. ``2025-10-03T06:00``:
    how results and titles name a departure or a forecast issue."""
    return str(np.datetime64(t, "m"))
