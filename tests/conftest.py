"""Fake Open-Meteo server so no test touches the network."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import numpy as np
import pytest
import responses

from simulator.mapbuilder.landmask import point_is_land

TODAY = date(2026, 11, 13)


def _default_value(var: str, lat: float, lon: float, hour: int):
    # Previous Runs API: <var>_previous_dayN = the base value + N (directions unchanged),
    # so tests can tell the lead days apart
    m = re.fullmatch(r"(.+)_previous_day(\d)", var)
    if m:
        base = _default_value(m.group(1), lat, lon, hour)
        return base if "direction" in var else base + int(m.group(2))
    table = {
        "wind_speed_10m": 5.0 + 0.1 * hour,
        "wind_direction_10m": 270.0,
        "wind_gusts_10m": 8.0,
        "pressure_msl": 1013.0,
        "precipitation": 0.5,
        "weather_code": 3,
        "wave_height": 1.0,
        "wave_direction": 90.0,
        "wave_period": 6.0,
        "swell_wave_height": 0.5,
        "swell_wave_direction": 80.0,
        "swell_wave_period": 9.0,
        "ocean_current_velocity": 0.3,
        "ocean_current_direction": 45.0,
    }
    return table[var]


class FakeOpenMeteo:
    MARINE_VARS = {"wave_height", "wave_direction", "wave_period", "swell_wave_height",
                   "swell_wave_direction", "swell_wave_period", "ocean_current_velocity",
                   "ocean_current_direction"}

    def __init__(self, rsps: responses.RequestsMock):
        self.rsps = rsps
        self.value = _default_value  # tests may replace: f(var, lat, lon, hour)
        self.marine_land_is_null = True
        self.marine_all_null = False
        pattern = re.compile(r"https://(archive|marine|previous-runs)-api\.open-meteo\.com/v1/"
                             r"(archive|marine|forecast).*")
        rsps.add_callback(responses.GET, pattern, callback=self._handle)

    @property
    def calls(self) -> int:
        return len(self.rsps.calls)

    def _handle(self, request):
        q = parse_qs(urlparse(request.url).query)
        lats = [float(x) for x in q["latitude"][0].split(",")]
        lons = [float(x) for x in q["longitude"][0].split(",")]
        start = date.fromisoformat(q["start_date"][0])
        end = date.fromisoformat(q["end_date"][0])
        hourly = q["hourly"][0].split(",")
        n_hours = ((end - start).days + 1) * 24
        t0 = datetime.combine(start, datetime.min.time())
        times = [(t0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(n_hours)]
        land = point_is_land(np.array(lats), np.array(lons))
        out = []
        for lat, lon, is_land in zip(lats, lons, land):
            block = {"time": times}
            for var in hourly:
                marine = re.sub(r"_previous_day\d$", "", var) in self.MARINE_VARS
                null = marine and (self.marine_all_null or (self.marine_land_is_null and is_land))
                block[var] = [None if null else self.value(var, lat, lon, h) for h in range(n_hours)]
            out.append({"latitude": lat, "longitude": lon, "hourly": block,
                        "hourly_units": {v: "?" for v in hourly}})
        body = out if len(out) > 1 else out[0]
        return 200, {"Content-Type": "application/json"}, json.dumps(body)


@pytest.fixture
def fake_api():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        yield FakeOpenMeteo(rsps)


@pytest.fixture
def build_kwargs(tmp_path):
    """Common keyword arguments: isolated data dir/cache, quiet log, fixed 'today'."""
    lines: list[str] = []
    return {
        "data_dir": tmp_path / "data",
        "log": lines.append,
        "today": TODAY,
        "_lines": lines,
    }


def kw(build_kwargs: dict) -> dict:
    return {k: v for k, v in build_kwargs.items() if not k.startswith("_")}
