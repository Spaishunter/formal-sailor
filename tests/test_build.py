import json
from datetime import date

import numpy as np
import pytest

from simulator.mapbuilder import fetch as F
from simulator.mapbuilder.build import CoverageError, build_map
from simulator.utils.maps import load_map

from .conftest import kw

VI = dict(lat=18.40, lon=-64.57, cell_km=3.0, size=12)  # Virgin Islands, has land
FL = dict(lat=27.2, lon=-80.2, cell_km=3.0, size=12)  # Florida coast


def test_build_writes_self_contained_dataset(fake_api, build_kwargs, tmp_path):
    out = tmp_path / "vi.nc"
    ds = build_map("2025-03-01", "2025-03-02", **VI, out=out, **kw(build_kwargs))
    loaded = load_map(out)
    assert dict(loaded.sizes) == {"time": 48, "y": 12, "x": 12}
    for name in ["land_fraction", "land_mask", "wind_speed", "wind_direction", "wind_u", "wind_v",
                 "wind_gusts", "pressure_msl", "precipitation", "weather_code",
                 "wave_height", "wave_direction", "wave_period", "swell_height",
                 "swell_direction", "swell_period", "current_speed", "current_direction",
                 "current_u", "current_v", "waves_filled", "currents_filled"]:
        assert name in loaded, name
    assert loaded.land_mask.dtype == bool
    assert loaded.lat.shape == (12, 12) and loaded.lon.shape == (12, 12)
    assert loaded.wind_speed.attrs["units"] == "m s-1"
    assert "CC BY 4.0" in loaded.attrs["attribution"]
    params = json.loads(loaded.attrs["build_params"])
    assert params == {"start": "2025-03-01", "end": "2025-03-02", "lat": 18.4, "lon": -64.57,
                      "cell_km": 3.0, "size": 12, "step_hours": 1, "land_threshold": 0.5}
    sources = json.loads(loaded.attrs["sources"])
    assert sources["waves"]["model"] == "meteofrance_wave"
    assert sources["weather"]["model"] == "ecmwf_ifs"
    assert sources["currents"]["raw_fetched_at"]
    # Weather everywhere; marine on water only.
    land = loaded.land_mask.values
    assert land.any() and not land.all()
    assert not np.isnan(loaded.wind_speed.values).any()
    assert not np.isnan(loaded.wave_height.values[:, ~land]).any()
    assert np.isnan(loaded.wave_height.values[:, land]).all()
    np.testing.assert_allclose(loaded.wave_height.values[:, ~land], 1.0, rtol=1e-6)
    # u/v of a westerly wind (from 270 deg) point east.
    assert (loaded.wind_u.values > 0).all()
    np.testing.assert_allclose(loaded.wind_v.values, 0, atol=1e-5)
    assert ds is not None


def test_second_build_makes_zero_network_calls(fake_api, build_kwargs, tmp_path):
    first = build_map("2025-03-01", "2025-03-02", **VI, out=tmp_path / "a.nc", **kw(build_kwargs))
    n_first = fake_api.calls
    assert n_first > 0
    build_kwargs["_lines"].clear()
    second = build_map("2025-03-01", "2025-03-02", **VI, out=tmp_path / "b.nc", **kw(build_kwargs))
    assert fake_api.calls == n_first, "rebuild must be served entirely from the cache"
    assert any("total: 0 API requests" in line for line in build_kwargs["_lines"])
    for name in first.data_vars:
        np.testing.assert_array_equal(first[name].values, second[name].values)


def test_dates_before_marine_coverage_fail_clearly(fake_api, build_kwargs):
    with pytest.raises(CoverageError) as err:
        build_map("2021-06-01", "2021-06-03", **VI, **kw(build_kwargs))
    msg = str(err.value)
    assert "wave_height" in msg and "meteofrance_wave" in msg and "2021-10-01" in msg
    assert "current_speed" in msg and "2022-01-01" in msg
    assert "weather" not in msg.split("\n", 1)[1]  # IFS covers 2021
    assert fake_api.calls == 0


def test_future_or_reversed_dates_fail_before_fetching(fake_api, build_kwargs):
    with pytest.raises(CoverageError, match="2026-11-12"):
        build_map("2026-11-10", "2026-11-13", **VI, **kw(build_kwargs))
    with pytest.raises(CoverageError, match="before start"):
        build_map("2025-03-05", "2025-03-01", **VI, **kw(build_kwargs))
    assert fake_api.calls == 0


def test_all_null_marine_response_is_an_error(fake_api, build_kwargs):
    fake_api.marine_all_null = True
    with pytest.raises(CoverageError, match="wave_height .*returned no data"):
        build_map("2025-03-01", "2025-03-01", **VI, **kw(build_kwargs))


def test_direction_interpolation_across_wrap_end_to_end(fake_api, build_kwargs):
    lon0 = VI["lon"]
    base = fake_api.value

    def value(var, lat, lon, hour):
        if var == "wind_direction_10m":
            return 350.0 if lon < lon0 else 10.0
        if var == "wind_speed_10m":
            return 5.0
        return base(var, lat, lon, hour)

    fake_api.value = value
    ds = build_map("2025-03-01", "2025-03-01", **VI, **kw(build_kwargs))
    d = ds.wind_direction.values
    # Every cell is between 350 and 10 deg through north, never near 180.
    assert ((d >= 349.999) | (d <= 10.001)).all()
    # Cells near the boundary blend through north (0 deg), not through south.
    off_north = np.minimum(d, 360 - d)
    assert (off_north < 3).any()
    assert ((d > 350) & (d < 359.9)).any() and ((d > 0.1) & (d < 10)).any()


def test_coastal_gaps_are_filled_and_reported(fake_api, build_kwargs):
    ds = build_map("2025-03-01", "2025-03-01", **FL, **kw(build_kwargs))
    report = json.loads(ds.attrs["fill_report"])
    water = ~ds.land_mask.values
    assert report["wave_height"]["cells"] > 0
    assert report["wave_height"]["cells"] == int(ds.waves_filled.sum())
    assert ds.wave_height.attrs["filled_cells"] == report["wave_height"]["cells"]
    assert not np.isnan(ds.wave_height.values[:, water]).any()
    assert not (ds.waves_filled.values & ~water).any(), "never fill land cells"
    assert any("filled" in line for line in build_kwargs["_lines"])


def test_time_step_resampling(fake_api, build_kwargs):
    ds = build_map("2025-03-01", "2025-03-02", **VI, step_hours=3, **kw(build_kwargs))
    assert ds.sizes["time"] == 16
    assert np.diff(ds.time.values).astype("timedelta64[h]").astype(int).tolist() == [3] * 15
    p = ds.precipitation.values
    np.testing.assert_allclose(p[0], 0.5)  # first step: only the hour ending at 00:00
    np.testing.assert_allclose(p[1:], 1.5)  # 3 x 0.5 mm
    # Instantaneous variables are sampled, not averaged: speed = 5 + 0.1*hour.
    np.testing.assert_allclose(ds.wind_speed.values[2], 5.6, rtol=1e-5)


def test_plan_summary_and_budget(fake_api, build_kwargs):
    lines = build_kwargs["_lines"]
    assert build_map("2025-03-01", "2025-03-14", 26.5, -91.0, 5, 30, dry_run=True,
                     **kw(build_kwargs)) is None
    text = "\n".join(lines)
    assert "API requests" in text and "weighted calls" in text and "cell/source" in text
    assert "finer than the source data" in text
    with pytest.raises(F.BudgetExceeded, match="daily budget"):
        build_map("2025-03-01", "2025-03-14", 26.5, -91.0, 20, 30, dry_run=True, **kw(build_kwargs))
    assert fake_api.calls == 0


def test_build_rectangular_map(fake_api, build_kwargs, tmp_path):
    out = tmp_path / "rect.nc"
    build_map("2025-03-01", "2025-03-01", **dict(VI, size_y=5), out=out, **kw(build_kwargs))
    ds = load_map(out)
    assert dict(ds.sizes) == {"time": 24, "y": 5, "x": 12}
    assert ds.lat.shape == (5, 12) and ds.attrs["grid_size_y"] == 5
    assert json.loads(ds.attrs["build_params"])["size_y"] == 5
    assert np.isfinite(ds.wind_speed.values).all()
