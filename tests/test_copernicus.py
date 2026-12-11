"""Copernicus provider (ERA5 + Copernicus Marine) with fake clients. No network."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from simulator.mapbuilder import copernicus as C
from simulator.mapbuilder.build import CoverageError, build_map
from simulator.utils.maps import load_map
from simulator.mapbuilder.cli import main

from .conftest import TODAY

U10, V10 = 3.0, -4.0          # wind blowing towards the SE, i.e. from 323.13 deg
CUR_U, CUR_V = 0.3, 0.4       # current flowing towards 36.87 deg


class FakeCDS:
    """Stands in for ``cdsapi.Client``; writes the file layout the new CDS returns."""

    def __init__(self, as_zip: bool = False, fail: Exception | None = None):
        self.calls: list[dict] = []
        self.as_zip = as_zip
        self.fail = fail

    def retrieve(self, name, request, target):
        assert name == C.CDS_DATASET
        if self.fail:
            raise self.fail
        self.calls.append(request)
        n, w, s, e = request["area"]
        lat = np.arange(s, n + 1e-9, 0.25)[::-1]          # ERA5 latitudes descend
        lon = np.arange(w, e + 1e-9, 0.25)
        y, m = int(request["year"][0]), int(request["month"][0])
        times = np.array([np.datetime64(f"{y}-{m:02d}-{int(d):02d}T{t}")
                          for d in request["day"] for t in request["time"]], "datetime64[ns]")
        shape = (times.size, lat.size, lon.size)
        coords = {"valid_time": times, "latitude": lat, "longitude": lon,
                  "number": 0, "expver": ("valid_time", np.array(["0001"] * times.size))}
        dims = ("valid_time", "latitude", "longitude")
        inst = xr.Dataset({"u10": (dims, np.full(shape, U10)), "v10": (dims, np.full(shape, V10)),
                           "msl": (dims, np.full(shape, 101300.0))}, coords)
        accum = xr.Dataset({"tp": (dims, np.full(shape, 0.0005)),
                            "fg10": (dims, np.full(shape, 9.0))}, coords)
        if self.as_zip:
            tmp = Path(target).parent
            inst.to_netcdf(tmp / "instant.nc", engine="h5netcdf")
            accum.to_netcdf(tmp / "accum.nc", engine="h5netcdf")
            with zipfile.ZipFile(target, "w") as z:
                z.write(tmp / "instant.nc", "data_stream-oper_stepType-instant.nc")
                z.write(tmp / "accum.nc", "data_stream-oper_stepType-accum.nc")
        else:
            xr.merge([inst, accum], compat="override").to_netcdf(target, engine="h5netcdf")


class FakeMarine:
    """Stands in for ``copernicusmarine.subset``."""

    def __init__(self):
        self.calls: list[dict] = []

    def __call__(self, **kw):
        self.calls.append(kw)
        step = 1 / 12
        lat = np.arange(kw["minimum_latitude"], kw["maximum_latitude"] + 1e-9, step)
        lon = np.arange(kw["minimum_longitude"], kw["maximum_longitude"] + 1e-9, step)
        t0, t1 = np.datetime64(kw["start_datetime"]), np.datetime64(kw["end_datetime"])
        if kw["dataset_id"] == C.WAVES_DATASET:
            times = np.arange(t0, t1 + np.timedelta64(1, "h"), np.timedelta64(3, "h"))
            hours = ((times - t0) / np.timedelta64(1, "h"))[:, None, None]
            shape = (times.size, lat.size, lon.size)
            ramp = np.broadcast_to(1.0 + 0.03 * hours, shape)    # Hs grows 0.03 m per hour
            data = {"VHM0": ramp, "VMDR": np.full(shape, 90.0), "VTM10": np.full(shape, 6.0),
                    "VHM0_SW1": np.full(shape, 0.5), "VMDR_SW1": np.full(shape, 80.0),
                    "VTM01_SW1": np.full(shape, 9.0)}
            dims = ("time", "latitude", "longitude")
            ds = xr.Dataset({k: (dims, v) for k, v in data.items()},
                            {"time": times, "latitude": lat, "longitude": lon})
        else:
            times = np.arange(t0, t1 + np.timedelta64(1, "h"), np.timedelta64(1, "h"))
            shape = (times.size, 1, lat.size, lon.size)
            dims = ("time", "depth", "latitude", "longitude")
            ds = xr.Dataset({"utotal": (dims, np.full(shape, CUR_U)),
                             "vtotal": (dims, np.full(shape, CUR_V))},
                            {"time": times, "depth": [0.494], "latitude": lat, "longitude": lon})
        ds.to_netcdf(Path(kw["output_directory"]) / kw["output_filename"], engine="h5netcdf")


SITE = dict(lat=26.5, lon=-91.0, cell_km=10, size=12)     # open Gulf of Mexico


def build(tmp_path, cds, marine, start="2025-03-01", end="2025-03-02", **kw):
    lines: list[str] = []
    ds = build_map(start, end, **SITE, provider="copernicus", data_dir=tmp_path,
                   cds_client=cds, cmems_subset=marine, today=TODAY, log=lines.append, **kw)
    return ds, lines


def test_end_to_end_values_units_and_metadata(tmp_path):
    cds, marine = FakeCDS(), FakeMarine()
    ds, _ = build(tmp_path, cds, marine)
    assert ds.sizes["time"] == 48 and ds.sizes["x"] == 12
    assert ds.attrs["provider"] == "copernicus" and ds.attrs["format_version"] == "3"
    assert "Copernicus" in ds.attrs["attribution"]
    assert "weather_code" not in ds
    np.testing.assert_allclose(ds.wind_speed, 5.0, rtol=1e-5)
    np.testing.assert_allclose(ds.wind_direction, 323.1301, atol=1e-3)
    np.testing.assert_allclose(ds.wind_u, U10, atol=1e-4)
    np.testing.assert_allclose(ds.pressure_msl, 1013.0, rtol=1e-6)      # Pa -> hPa
    np.testing.assert_allclose(ds.precipitation, 0.5, rtol=1e-5)         # m -> mm
    np.testing.assert_allclose(ds.current_speed, 0.5, rtol=1e-5)
    np.testing.assert_allclose(ds.current_direction, 36.8699, atol=1e-3)  # flows TO
    # 3-hourly wave ramp interpolated linearly to every hour
    expected = 1.0 + 0.03 * np.arange(48)
    np.testing.assert_allclose(ds.wave_height.isel(x=5, y=5), expected, rtol=1e-5)
    assert ds.wave_height.attrs["source_model"] == "mfwam (cmems)"
    src = json.loads(ds.attrs["sources"])
    assert src["weather"]["model"] == "era5" and src["currents"]["files"]
    # the file is saved under its own name next to Open-Meteo maps
    saved = list((tmp_path / "maps").glob("*_copernicus.nc"))
    assert len(saved) == 1
    assert load_map(saved[0]).attrs["provider"] == "copernicus"


def test_requests_cover_the_map(tmp_path):
    cds, marine = FakeCDS(), FakeMarine()
    ds, _ = build(tmp_path, cds, marine)
    n, w, s, e = cds.calls[0]["area"]
    assert s < float(ds.lat.min()) and n > float(ds.lat.max())
    assert w < float(ds.lon.min()) and e > float(ds.lon.max())
    waves = next(c for c in marine.calls if c["dataset_id"] == C.WAVES_DATASET)
    assert waves["end_datetime"] == "2025-03-03T00:00:00"        # brackets 22:00, 23:00
    cur = next(c for c in marine.calls if c["dataset_id"] == C.CURRENTS_DATASET)
    assert cur["variables"] == ["utotal", "vtotal"] and cur["maximum_depth"] == 1.0


def test_second_build_downloads_nothing(tmp_path):
    cds, marine = FakeCDS(), FakeMarine()
    build(tmp_path, cds, marine)
    n_cds, n_marine = len(cds.calls), len(marine.calls)
    build(tmp_path, cds, marine)
    assert (len(cds.calls), len(marine.calls)) == (n_cds, n_marine)


def test_cds_zip_with_two_step_types_is_merged(tmp_path):
    ds, _ = build(tmp_path, FakeCDS(as_zip=True), FakeMarine())
    np.testing.assert_allclose(ds.wind_gusts, 9.0)
    np.testing.assert_allclose(ds.precipitation, 0.5, rtol=1e-5)


def test_month_boundary_splits_era5_requests(tmp_path):
    cds = FakeCDS()
    ds, _ = build(tmp_path, cds, FakeMarine(), start="2025-03-31", end="2025-04-01")
    assert [c["month"] for c in cds.calls] == [["03"], ["04"]]
    assert ds.sizes["time"] == 48


def test_dry_run_and_coverage_errors_download_nothing(tmp_path):
    cds, marine = FakeCDS(), FakeMarine()
    ds, lines = build(tmp_path, cds, marine, dry_run=True)
    assert ds is None and not cds.calls and not marine.calls
    assert any("no per-point quota" in line for line in lines)
    with pytest.raises(CoverageError, match="era5"):                     # ERA5 lags ~6 days
        build(tmp_path, cds, marine, start="2026-11-05", end="2026-11-10")
    with pytest.raises(CoverageError, match="mfwam"):                    # waves from 2022-11-02
        build(tmp_path, cds, marine, start="2022-10-30", end="2022-11-03")
    assert not cds.calls and not marine.calls


def test_missing_credentials_give_a_hint(tmp_path):
    with pytest.raises(C.CopernicusError, match="cdsapirc"):
        build(tmp_path, FakeCDS(fail=Exception("401 Unauthorized")), FakeMarine())
    assert not list((tmp_path / "cache" / "copernicus").glob("era5_*.nc"))  # no half file


def test_hourly_interpolation_never_extrapolates():
    t = np.array(["2025-03-01T03", "2025-03-01T06"], "datetime64[h]")
    target = np.arange(np.datetime64("2025-03-01T02", "h"), np.datetime64("2025-03-01T08", "h"))
    out = C._hourly(t, np.array([[1.0], [4.0]]), target)[:, 0]
    np.testing.assert_allclose(out[1:5], [1, 2, 3, 4])
    assert np.isnan(out[0]) and np.isnan(out[5])


def test_cli_dry_run_copernicus(tmp_path, capsys):
    code = main(["build", "--start", "2025-03-01", "--end", "2025-03-02", "--lat", "18.4",
                 "--lon", "-64.57", "--cell-km", "20", "--size", "100", "--provider",
                 "copernicus", "--data-dir", str(tmp_path), "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0 and "2000 x 2000 km" in out and "no per-point quota" in out
    assert "3 downloads" in out                      # one ERA5 month + waves + currents
    assert not (tmp_path / "cache").exists()         # dry run touches nothing
