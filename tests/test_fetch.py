from datetime import date

import numpy as np
import pytest

from simulator.mapbuilder import fetch as F
from simulator.mapbuilder.grid import GridSpec
from simulator.mapbuilder.sources import CURRENTS, WAVES, WEATHER, o1280_lattice


def test_request_weight():
    assert F.request_weight(100, 14, 6) == 100
    assert F.request_weight(100, 28, 6) == 200
    assert F.request_weight(100, 14, 15) == 150
    assert F.request_weight(1, 1, 1) == 1


def test_rate_limiter_paces_by_weight():
    now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s

    lim = F.RateLimiter({"minute": 300, "hour": 10_000, "day": 10_000}, clock=lambda: now[0], sleep=sleep)
    for _ in range(3):
        lim.acquire(100)
    assert slept == []
    lim.acquire(100)
    assert len(slept) == 1 and 59 < slept[0] <= 61
    with pytest.raises(F.BudgetExceeded):
        lim.acquire(500)


@pytest.mark.parametrize("source", [WEATHER, WAVES, CURRENTS])
def test_lattice_covers_the_map_with_margin(source):
    g = GridSpec(26.5, -91.0, cell_km=5, size=30)
    plan = F.plan_source(source, g, date(2025, 3, 1), date(2025, 3, 14))
    lat_min, lat_max, lon_min, lon_max = g.bbox
    assert plan.lat.min() < lat_min and plan.lat.max() > lat_max
    assert plan.lon.min() < lon_min and plan.lon.max() > lon_max
    assert all(b.n_locations <= F.DEFAULT_BATCH_SIZE for b in plan.batches)
    assert sum(b.n_locations for b in plan.batches) == len(plan.lat)
    # Lattice spacing matches the native resolution (no per-cell requests).
    assert len(plan.lat) < 2 * (g.extent_km / source.resolution_km + 4) ** 2


def test_o1280_ring_spacing():
    lat, lon = o1280_lattice(26.4, 26.5, -91.1, -90.8)
    target = lat[np.argmin(np.abs(lat - 26.4675))]  # a row the live API returned
    row = np.sort(lon[lat == target])
    assert np.diff(row) == pytest.approx(0.0991, abs=2e-4)  # matches the live API
