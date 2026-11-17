"""Archived forecasts (sailor-map forecasts) on the fake Open-Meteo server."""

import numpy as np
import pytest

from simulator.mapbuilder.build import build_map
from simulator.mapbuilder.forecasts import build_forecasts, default_path, forecast_source
from simulator.rhplan.config import ForecastSpec
from simulator.rhplan.forecast import make_forecaster

from .conftest import kw

VI = dict(lat=18.40, lon=-64.57, cell_km=3.0, size=12)


@pytest.fixture
def map_path(fake_api, build_kwargs, tmp_path):
    out = tmp_path / "data" / "maps" / "vi.nc"
    build_map("2025-03-01", "2025-03-03", **VI, out=out, **kw(build_kwargs))
    return out


def test_lead_day_L_is_previous_day_L_plus_1(fake_api, map_path):
    ds = build_forecasts(map_path, max_lead_day=2, log=lambda m: None)
    assert default_path(map_path).exists()
    assert ds.wind_speed.dims == ("lead_day", "time", "y", "x")
    assert list(ds.lead_day.values) == [0, 1, 2]
    # fake: wind_speed_10m = 5 + 0.1 h; _previous_dayN adds N; lead L is previous_day(L + 1)
    for lead in range(3):
        np.testing.assert_allclose(ds.wind_speed.sel(lead_day=lead).isel(time=0), 5.0 + lead + 1,
                                   rtol=1e-5)
        np.testing.assert_allclose(ds.wind_gusts.sel(lead_day=lead).isel(time=0), 8.0 + lead + 1,
                                   rtol=1e-5)
    # wind from the west (270 deg) moves east: u = +speed, v = 0
    np.testing.assert_allclose(ds.wind_u, ds.wind_speed, rtol=1e-4)
    np.testing.assert_allclose(ds.wind_v, 0.0, atol=1e-4)
    assert "CC BY 4.0" in ds.attrs["attribution"]
    assert not ds.forecast_filled.any()


def test_second_fetch_makes_zero_network_calls(fake_api, map_path, tmp_path):
    build_forecasts(map_path, max_lead_day=1, log=lambda m: None)
    n = fake_api.calls
    build_forecasts(map_path, max_lead_day=1, out=tmp_path / "again.nc", log=lambda m: None)
    assert fake_api.calls == n


def test_dry_run_fetches_nothing(fake_api, map_path):
    n = fake_api.calls
    lines = []
    assert build_forecasts(map_path, dry_run=True, log=lines.append) is None
    assert fake_api.calls == n and any("weighted calls" in line for line in lines)


def test_only_models_with_archived_gusts_are_accepted():
    with pytest.raises(ValueError, match="gusts"):
        forecast_source(model="ecmwf_ifs")
    with pytest.raises(ValueError):
        forecast_source(max_lead_day=7)


def test_archived_forecaster_uses_the_archive_by_lead_day(fake_api, map_path):
    import xarray as xr
    build_forecasts(map_path, max_lead_day=2, log=lambda m: None)
    truth = xr.load_dataset(map_path)
    fc = make_forecaster(truth, ForecastSpec(kind="archive", archive=str(default_path(map_path))))
    f = fc.issue(np.datetime64("2025-03-01T00"), 48)
    day0 = f.wind_speed.sel(time="2025-03-01").isel(y=0, x=0).values
    day1 = f.wind_speed.sel(time="2025-03-02").isel(y=0, x=0).values
    hours = np.arange(24)
    np.testing.assert_allclose(day0, 5.0 + 0.1 * hours + 1, rtol=1e-5)    # lead 0: previous_day1
    np.testing.assert_allclose(day1, 5.0 + 0.1 * (24 + hours) + 2, rtol=1e-5)  # lead 1: previous_day2
    # waves have no archive: they come from the synthetic fallback, not the archive
    assert "wave_height" in f and np.isfinite(f.wave_height).any()
