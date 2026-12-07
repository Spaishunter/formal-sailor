"""Archived ECMWF Open Data forecasts (sailor-map forecasts --provider ecmwf), on a fake
archive: no network, no GRIB decoding."""

from datetime import datetime

import numpy as np
import pytest

from simulator.mapbuilder import ecmwf_forecasts as E
from simulator.mapbuilder.build import build_map
from planners.utils.forecast import ForecastSpec, make_forecaster

from .conftest import kw

VI = dict(lat=18.40, lon=-64.57, cell_km=3.0, size=12)
DAY0 = datetime(2025, 2, 28, 12)            # the run before the map's first day


class FakeArchive:
    """Global fields that encode the run and the step: wind u = 100 * (run day) + step,
    gusts 8, waves 2 m from 270 deg, currents 0.3 m/s east except on a land column, where
    ``lsm`` = 1 and the waves are missing. Gusts are ``10fg`` at steps <= 90 and from 150,
    ``10fg3`` between, as in the archive."""

    def __init__(self):
        self.calls = 0

    def __call__(self, session, run, stream, step, params):
        self.calls += 1
        day = (run - DAY0).days
        land = np.zeros((E.NJ, E.NI), bool)
        land[:, 1000] = True                                        # lon 70 W
        f = {}
        for p in params:
            if p == "10fg" and 90 < step < 150 or p == "10fg3" and not 90 < step < 150:
                continue
            if p == "10u":
                v = np.full((E.NJ, E.NI), 100.0 * day + step)
            elif p == "10v":
                v = np.zeros((E.NJ, E.NI))
            elif p in ("10fg", "10fg3"):
                v = np.full((E.NJ, E.NI), 300.0 + 100.0 * day + step)
            elif p == "sve":
                v = np.where(land, 0.0, 0.3)
            elif p == "svn":
                v = np.zeros((E.NJ, E.NI))
            elif p == "lsm":
                v = land.astype(float)
            elif p == "swh":
                v = np.where(land, np.nan, 2.0)
            elif p == "mwd":
                v = np.where(land, np.nan, 270.0)
            else:
                continue
            f[p] = v
        return f


@pytest.fixture
def map_path(fake_api, build_kwargs, tmp_path):
    out = tmp_path / "data" / "maps" / "vi.nc"
    build_map("2025-03-01", "2025-03-02", **VI, out=out, **kw(build_kwargs))
    return out


def test_available_steps_follow_the_archive():
    assert E.available_steps(12) == [0, 3, 6, 9, 12]
    s = E.available_steps(156)
    assert s[-3:] == [144, 150, 156] and s[1] - s[0] == 3


def test_lead_day_L_is_the_run_of_the_day_before_at_step_12_plus_24L(map_path, tmp_path):
    fake = FakeArchive()
    ds = E.build_ecmwf_forecasts(map_path, max_lead_day=1, fetch=fake, cache_dir=tmp_path / "c",
                                 log=lambda m: None)
    assert E.default_path(map_path).exists()
    assert ds.wind_u.dims == ("lead_day", "time", "y", "x") and list(ds.lead_day.values) == [0, 1]
    t = ds.time.values
    day = ((t.astype("datetime64[D]") - np.datetime64("2025-03-01")) / np.timedelta64(1, "D")).astype(int)
    hour = (t - t.astype("datetime64[D]")) / np.timedelta64(1, "h")
    for lead in (0, 1):
        run_day = day - lead                                      # the issue day D; run 12 UTC of D - 1
        expect = 100.0 * run_day + 12 + 24 * lead + hour         # u = 100 * (run day) + step
        got = ds.wind_u.sel(lead_day=lead).isel(y=0, x=0).values
        ok = run_day >= 0                                         # earlier issue days: no run fetched
        np.testing.assert_allclose(got[ok], expect[ok], rtol=1e-5)
        assert np.isnan(got[~ok]).all()
        # both gust names make one field, interpolated like the rest
        np.testing.assert_allclose(ds.wind_gusts.sel(lead_day=lead).isel(y=0, x=0).values[ok],
                                   300.0 + expect[ok], rtol=1e-5)
    np.testing.assert_allclose(ds.wind_direction.isel(lead_day=0, time=5), 270.0, atol=1e-3)
    np.testing.assert_allclose(ds.wave_height.isel(lead_day=0, time=0), 2.0, rtol=1e-5)
    np.testing.assert_allclose(ds.wave_direction.isel(lead_day=0, time=0), 270.0, atol=1e-3)
    assert "current_u" not in ds                                  # currents are opt-in
    assert "ECMWF" in ds.attrs["attribution"]


def test_currents_opt_in_masked_on_ecmwf_land_and_cached(map_path, tmp_path):
    fake = FakeArchive()
    ds = E.build_ecmwf_forecasts(map_path, max_lead_day=0, fetch=fake, cache_dir=tmp_path / "c",
                                 currents=True, out=tmp_path / "a.nc", log=lambda m: None)
    water = ~__import__("xarray").open_dataset(map_path).land_mask.values
    cur = ds.current_u.isel(lead_day=0, time=0).values
    np.testing.assert_allclose(cur[water], 0.3, rtol=1e-5)       # the land column never leaks its 0 in
    np.testing.assert_allclose(ds.current_direction.isel(lead_day=0, time=0).values[water], 90.0, atol=1e-3)
    n = fake.calls
    E.build_ecmwf_forecasts(map_path, max_lead_day=0, fetch=fake, cache_dir=tmp_path / "c",
                            currents=True, out=tmp_path / "b.nc", log=lambda m: None)
    assert fake.calls == n                                        # every run came from the cache


def test_archived_forecaster_uses_the_ecmwf_waves(map_path, tmp_path):
    E.build_ecmwf_forecasts(map_path, max_lead_day=1, fetch=FakeArchive(), cache_dir=tmp_path / "c",
                            log=lambda m: None)
    from simulator.utils.maps import load_map
    truth = load_map(map_path)
    fc = make_forecaster(truth, ForecastSpec(kind="archive", archive=str(E.default_path(map_path))))
    issued = fc.issue(np.datetime64("2025-03-02T00:00"), 24)
    water = ~truth.land_mask.values
    np.testing.assert_allclose(issued.wave_height.values[:, water], 2.0, rtol=1e-5)


def test_dry_run_fetches_nothing(map_path):
    fake = FakeArchive()
    assert E.build_ecmwf_forecasts(map_path, fetch=fake, dry_run=True, log=lambda m: None) is None
    assert fake.calls == 0
