"""simulator.utils: the helpers shared by the components."""

from __future__ import annotations

import json

import numpy as np
import pytest

from simulator.utils import parallel
from simulator.utils.angles import (angle_diff, bearing_deg, direction_to_uv, to_components,
                                    uv_to_speed_dir, wrap180)
from simulator.utils.jsonio import to_json
from simulator.utils.stats import (by_level_and_controller, lost_reasons, start_weeks,
                                   week_bootstrap, wilson)


def test_bearings_and_wrapping():
    assert bearing_deg(0.0, 1.0) == pytest.approx(0.0)
    assert bearing_deg(1.0, 0.0) == pytest.approx(90.0)
    assert bearing_deg(-1.0, 0.0) == pytest.approx(270.0)
    assert np.isnan(bearing_deg(np.nan, 1.0))
    assert wrap180(190.0) == pytest.approx(-170.0)
    assert wrap180(-180.0) == pytest.approx(-180.0)
    assert angle_diff(350.0, 10.0) == pytest.approx(20.0)
    assert angle_diff(10.0, 350.0) == pytest.approx(20.0)
    e, n = to_components(np.array([0.0, 90.0]), 2.0)
    np.testing.assert_allclose(e, [0.0, 2.0], atol=1e-12)
    np.testing.assert_allclose(n, [2.0, 0.0], atol=1e-12)


@pytest.mark.parametrize("convention", ["from", "to"])
def test_speed_direction_round_trip(convention):
    rng = np.random.default_rng(0)
    speed, deg = rng.uniform(0.1, 20, 50), rng.uniform(0, 360, 50)
    u, v = direction_to_uv(speed, deg, convention)
    s2, d2 = uv_to_speed_dir(u, v, convention)
    np.testing.assert_allclose(s2, speed)
    np.testing.assert_allclose(angle_diff(d2, deg), 0.0, atol=1e-9)
    # wind FROM the north moves south
    u, v = direction_to_uv(np.array(10.0), np.array(0.0), "from")
    assert (float(u), float(v)) == pytest.approx((0.0, -10.0))


def test_stats_helpers():
    lo, hi = wilson(5, 10)
    assert lo < 0.5 < hi and 0.0 <= lo and hi <= 1.0
    assert all(np.isnan(wilson(0, 0)))
    lo, hi = week_bootstrap(np.ones(6), np.array([1, 1, 2, 2, 3, 3]))
    assert lo == hi == 1.0
    rows = [dict(level="c", controller="b", start="2025-10-23T00:00", outcome="lost", lost_reason="grounded"),
            dict(level="a", controller="x", start="2025-10-23T00:00", outcome="success", lost_reason=None),
            dict(level="c", controller="a", start="2025-10-30T00:00", outcome="lost", lost_reason="grounded"),
            dict(level="c", controller="b", start="2025-10-30T00:00", outcome="lost", lost_reason="lost (damage)")]
    groups = [(lv, c, len(rr)) for lv, c, rr in by_level_and_controller(rows)]
    assert groups == [("a", "x", 1), ("c", "b", 2), ("c", "a", 1)]
    w = start_weeks(rows)
    assert w[0] == w[1] != w[2]
    assert lost_reasons(rows) == {"grounded": 2, "lost (damage)": 1}


def test_to_json_handles_numpy():
    o = dict(i=np.int64(3), f=np.float32(0.5), b=np.bool_(True), a=np.arange(3),
             t=np.datetime64("2025-10-23T00", "ns"))
    back = json.loads(json.dumps(o, default=to_json))
    assert back == dict(i=3, f=0.5, b=True, a=[0, 1, 2], t="2025-10-23T00:00:00.000000000")


def _scaled(x: int) -> int:
    return x * parallel.shared["factor"]


@pytest.mark.parametrize("method", ["fork", "spawn"])
def test_pmap_shares_state_with_the_workers(method, monkeypatch):
    import multiprocessing as mp
    if method not in mp.get_all_start_methods():
        pytest.skip(f"no {method} on this platform")
    monkeypatch.setattr(parallel.mp, "get_all_start_methods", lambda: [method])
    saved = dict(parallel.shared)
    parallel.shared["factor"] = 3
    try:
        assert sorted(parallel.pmap(_scaled, range(6), workers=2)) == [0, 3, 6, 9, 12, 15]
        assert parallel.pmap(_scaled, range(3)) == [0, 3, 6]          # serial keeps the order
    finally:
        parallel.shared.clear()
        parallel.shared.update(saved)
