"""OpenCPN's Weather Routing plugin as a comparison controller (``opencpn``).

The plugin (xWeatherRouting: github.com/rgleason/weather_routing_pi and the
pob220/xweather_routing_pi fork, GPL-3) has a JSON headless runner since about
1.30: OpenCPN started with ``WR_HEADLESS_SCENARIO=<json>``,
``WR_HEADLESS_OUTPUT=<json>`` and ``WR_HEADLESS_GRIB_FILE=<grib>`` routes one
leg, writes the result as JSON and exits. This module drives it, one OpenCPN
launch per route, the way the plugin's own ``tools/headless-testing/run_headless.py``
does (``opencpn --configdir=<profile> --no_opengl``):

- ``write_grib1``: the day's forecast wind (10 m u/v) as a GRIB1 file on a
  regular lat/lon grid, written in pure Python (no eccodes);
- ``write_boat``: the vessel's polar (``external.polar_text``) and the plugin's
  boat file that points to it;
- ``leg_scenario``: the headless scenario of one leg;
- ``OpenCPN``: the program (``OPENCPN_HOME``) and a separate profile folder
  (``OPENCPN_PROFILE``) with the GRIB and Weather Routing plugins enabled;
  ``route()`` runs one scenario;
- ``OpenCPNPolicy``: routes each leg with it and sails it like every route
  (``routing.RouteFollowingPolicy``, the same route following as ``gweatherrouting``).

OpenCPN is not a Python package and is never required: ``find_opencpn()``
returns None without it, and the pipeline then refuses ``--controllers opencpn``
with the setup hint. Land comes from the plugin's own GSHHG shoreline, not from
our map's land mask. Written against the plugin's documented scenario and
result keys (``docs/headless_scenarios.md``, ``src/headless/RoutingScenarioJson.cpp``),
but not run here: OpenCPN was not installed when this was written.
"""

from __future__ import annotations

import math
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from simulator.utils.jsonio import read_json, write_json
from .base import register
from .external import ExternalRoutePolicy, MapGeo, polar_text

SETUP_HINT = ('the "opencpn" baseline needs OpenCPN with the Weather Routing plugin and its JSON '
              'headless runner (xWeatherRouting 1.30 or later): set OPENCPN_HOME to the folder with '
              'the opencpn executable, and OPENCPN_PROFILE to a separate profile folder in which '
              'the GRIB and Weather Routing plugins are enabled; see doc/codedoc/baselines/baselines.opencpn.md')


# --- GRIB1 ----------------------------------------------------------------------------------
def _sm(v: int, nbytes: int) -> bytes:
    """Sign-magnitude integer (GRIB1's signed format), big-endian."""
    mag = abs(int(v))
    if mag >= 1 << (8 * nbytes - 1):
        raise ValueError(f"{v} does not fit into {nbytes} bytes")
    return (mag | ((1 << (8 * nbytes - 1)) if v < 0 else 0)).to_bytes(nbytes, "big")


def _ibm(v: float, round_down: bool = True) -> tuple[bytes, float]:
    """IBM single-precision float (GRIB1's reference value) and the value it
    decodes to, rounded towards -inf when ``round_down`` (so it is <= v)."""
    if v == 0:
        return b"\0\0\0\0", 0.0
    s, a = (1, -v) if v < 0 else (0, v)
    e = math.floor(math.log(a, 16)) + 1
    m = a / 16.0 ** e
    if m >= 1.0:
        e, m = e + 1, m / 16.0
    elif m < 1.0 / 16:
        e, m = e - 1, m * 16.0
    up = (s == 1) == round_down            # round the magnitude up for negatives
    mant = math.ceil(m * 2 ** 24) if up else math.floor(m * 2 ** 24)
    if mant >= 1 << 24:
        e, mant = e + 1, mant >> 4
    word = (s << 31) | ((e + 64) << 24) | mant
    val = (-1 if s else 1) * mant / 2 ** 24 * 16.0 ** e
    return struct.pack(">I", word), val


def _pds(param: int, issue, lead_h: int, decimals: int) -> bytes:
    """Product definition section: NCEP (centre 7, table 2), GRIB with a GDS and no
    bitmap, 10 m above ground (level type 105), forecast ``lead_h`` hours after
    ``issue`` (time unit hours, time range indicator 0)."""
    t = np.datetime64(issue, "m").item()
    if not 0 <= lead_h <= 255:
        raise ValueError(f"lead time {lead_h} h outside 0..255")
    return (bytes([0, 0, 28, 2, 7, 96, 255, 0x80, param, 105]) + (10).to_bytes(2, "big")
            + bytes([(t.year - 1) % 100 + 1, t.month, t.day, t.hour, t.minute, 1, lead_h, 0, 0])
            + b"\0\0" + bytes([0, (t.year - 1) // 100 + 1, 0]) + _sm(decimals, 2))


def grib1_message(values: np.ndarray, param: int, issue, lead_h: int, lat_n: float,
                  lon_w: float, d_deg: float, decimals: int = 2) -> bytes:
    """One GRIB1 message: field ``values`` [nlat, nlon] (row 0 = north, column 0 =
    west, as in most GRIB files) of NCEP table-2 parameter ``param`` (33 = u,
    34 = v wind, m/s, components to the east and north) at 10 m, valid ``lead_h``
    hours after ``issue``, on a regular lat/lon grid of spacing ``d_deg``. Simple
    packing, 16 bits, ``decimals`` decimal digits."""
    nlat, nlon = values.shape
    mdeg = lambda d: _sm(int(round(d * 1000)), 3)  # noqa: E731
    lat_s, lon_e = lat_n - (nlat - 1) * d_deg, lon_w + (nlon - 1) * d_deg
    gds = (bytes([0, 0, 32, 0, 255, 0]) + nlon.to_bytes(2, "big") + nlat.to_bytes(2, "big")
           + mdeg(lat_n) + mdeg(lon_w) + bytes([0x80]) + mdeg(lat_s) + mdeg(lon_e)
           + int(round(d_deg * 1000)).to_bytes(2, "big") * 2 + bytes([0]) + b"\0" * 4)
    y = np.asarray(values, float).ravel() * 10.0 ** decimals
    ref, r = _ibm(float(y.min()))
    x = np.clip(np.round(y - r), 0, 65535).astype(">u2").tobytes()
    n = 11 + len(x)
    pad = n % 2                                # sections have an even length
    bds = ((n + pad).to_bytes(3, "big") + bytes([8 * pad]) + _sm(0, 2) + ref + bytes([16])
           + x + b"\0" * pad)
    body = _pds(param, issue, lead_h, decimals) + gds + bds
    return b"GRIB" + (8 + len(body) + 4).to_bytes(3, "big") + b"\x01" + body + b"7777"


def write_grib1(path, fc_env, geo: MapGeo, d_deg: float | None = None, every_h: int = 1) -> dict:
    """The wind of the forecast ``fc_env`` as GRIB1 (u and v at 10 m, one pair of
    messages per ``every_h`` forecast hours, issue time = the forecast's first
    step) on a lat/lon grid covering the map, spacing ``d_deg`` (default about
    one cell). Each grid point takes the map cell it falls in (nearest outside
    the map). Returns the grid (lat_n, lat_s, lon_w, lon_e, d_deg)."""
    c = fc_env.cell_km
    d = d_deg or round(c / 111.0, 3)
    lat0, lat1, lon0, lon1 = geo.grid.bbox
    lat_n, lat_s = math.ceil(lat1 / d) * d, math.floor(lat0 / d) * d
    lon_w, lon_e = math.floor(lon0 / d) * d, math.ceil(lon1 / d) * d
    lats = lat_n - np.arange(int(round((lat_n - lat_s) / d)) + 1) * d
    lons = lon_w + np.arange(int(round((lon_e - lon_w) / d)) + 1) * d
    LON, LAT = np.meshgrid(lons, lats)
    x, y = geo.grid.project(LAT, LON)
    half, half_y = fc_env.half_extent_km, fc_env.half_extent_y_km
    ix = np.clip(np.floor((x + half) / c).astype(int), 0, fc_env.x_km.size - 1)
    iy = np.clip(np.floor((y + half_y) / c).astype(int), 0, fc_env.y_km.size - 1)
    issue = fc_env.times[0]
    with open(path, "wb") as f:
        for k in range(0, fc_env.times.size, every_h):
            lead = int(round((fc_env.times[k] - issue) / np.timedelta64(1, "h")))
            if lead > 255:
                break
            u = -fc_env.wind_from_e[k][iy, ix]         # air motion to the east / north
            v = -fc_env.wind_from_n[k][iy, ix]
            f.write(grib1_message(u, 33, issue, lead, lat_n, lon_w, d))
            f.write(grib1_message(v, 34, issue, lead, lat_n, lon_w, d))
    return dict(lat_n=float(lat_n), lat_s=float(lats[-1]), lon_w=float(lon_w),
                lon_e=float(lons[-1]), d_deg=d)


def read_grib1(path) -> list[dict]:
    """Decode the messages ``write_grib1`` writes (for the tests)."""
    b = Path(path).read_bytes()
    out, i = [], 0
    while i < len(b) and b[i:i + 4] == b"GRIB":
        n = int.from_bytes(b[i + 4:i + 7], "big")
        m = b[i + 8:i + n]
        pds, gds = m[:28], m[28:60]
        bds = m[60:-4]
        nlon, nlat = int.from_bytes(gds[6:8], "big"), int.from_bytes(gds[8:10], "big")
        word = struct.unpack(">I", bds[6:10])[0]
        s, e, mant = word >> 31, (word >> 24) & 0x7F, word & 0xFFFFFF
        r = (-1 if s else 1) * mant / 2 ** 24 * 16.0 ** (e - 64)
        dec = int.from_bytes(pds[26:28], "big")
        dec = -(dec & 0x7FFF) if dec & 0x8000 else dec
        x = np.frombuffer(bds[11:11 + 2 * nlon * nlat], ">u2").astype(float)
        out.append(dict(param=pds[8], lead_h=pds[18], issue=(2000 + pds[12] if pds[24] == 21 else None,
                                                              pds[13], pds[14], pds[15]),
                        values=((r + x) / 10.0 ** dec).reshape(nlat, nlon)))
        i += n
    return out


# --- the OpenCPN process ----------------------------------------------------------------------
def find_opencpn(home=None) -> Path | None:
    """The OpenCPN executable: ``home`` (default: the ``OPENCPN_HOME`` environment
    variable) if it is the program itself, else ``opencpn.exe`` / ``opencpn`` in that
    folder (or its ``bin/``); None without one."""
    home = home or os.environ.get("OPENCPN_HOME")
    if not home:
        return None
    h = Path(home)
    if h.is_file():
        return h
    for name in ("opencpn.exe", "opencpn", "bin/opencpn.exe", "bin/opencpn"):
        if (h / name).is_file():
            return h / name
    return None


def find_profile(exe: Path, profile=None) -> Path:
    """The OpenCPN profile folder for the headless runs: ``profile``, else
    ``OPENCPN_PROFILE``, else ``<OpenCPN folder>/sailor-profile``."""
    p = profile or os.environ.get("OPENCPN_PROFILE")
    return Path(p) if p else Path(exe).parent / "sailor-profile"


def available(home=None, profile=None) -> bool:
    """True if OpenCPN is found and its profile folder exists (``opencpn.ini``)."""
    exe = find_opencpn(home)
    return exe is not None and (find_profile(exe, profile) / "opencpn.ini").is_file()


def headless_command(exe: Path, profile: Path, scenario: Path, output: Path, grib: Path,
                     timeout_s: float) -> tuple[list[str], dict]:
    """Command line and environment of one headless route, as in the plugin's
    ``run_headless.py``: inherited ``WR_HEADLESS_*`` variables are dropped, the
    plugin search path ``OPENCPN_PLUGIN_DIRS`` is passed on as it is."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("WR_HEADLESS_")}
    env.update(WR_HEADLESS_ROUTE_TEST="single", WR_HEADLESS_SCENARIO=str(scenario),
               WR_HEADLESS_OUTPUT=str(output), WR_HEADLESS_GRIB_FILE=str(grib),
               WR_HEADLESS_TIMEOUT_MS=str(int(timeout_s * 1000)), WR_HEADLESS_NO_EXIT="0",
               TZ="UTC")
    return [str(exe), f"--configdir={profile}", "--no_opengl"], env


class _Lock:
    """One OpenCPN at a time per profile (a second instance exits early through IPC)."""

    def __init__(self, path: Path):
        self.path = path

    def __enter__(self):
        self.f = open(self.path, "a+b")
        if os.name == "nt":
            import msvcrt
            while True:
                try:
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:            # LK_LOCK gives up after 10 s: try again
                    continue
        else:
            import fcntl
            fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        if os.name == "nt":
            import msvcrt
            self.f.seek(0)
            msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
        self.f.close()


def write_boat(vessel_cls, folder: Path) -> Path:
    """The vessel's polar as ``<folder>/vessel.pol`` and the plugin's boat file
    ``<folder>/vessel.xml`` pointing to it; returns the boat file."""
    folder.mkdir(parents=True, exist_ok=True)
    pol = folder / "vessel.pol"
    pol.write_text(polar_text(vessel_cls), encoding="utf-8", newline="\n")
    xml = folder / "vessel.xml"
    xml.write_text('<?xml version="1.0" encoding="utf-8" ?>\n'
                   '<OpenCPNWeatherRoutingBoat version="1.10" creator="formal-sailor">\n'
                   f'    <Polar FileName="{pol}" CrossOverPercentage="0" />\n'
                   '</OpenCPNWeatherRoutingBoat>\n', encoding="utf-8")
    return xml


def leg_scenario(start_ll, end_ll, start_time, boat: Path, land_margin_nm: float,
                 time_step_s: int = 3600) -> dict:
    """The plugin's headless scenario (schema 1) for one leg: GRIB wind only (no
    currents, no climatology, so it fails rather than route past the forecast),
    no motor, no wave limit (the GRIB has no waves), GSHHG land with a margin,
    no departure optimisation (the drone leaves now)."""
    return {"schemaVersion": 1, "name": "formal-sailor leg",
            "start": {"name": "start", "lat": float(start_ll[0]), "lon": float(start_ll[1])},
            "end": {"name": "checkpoint", "lat": float(end_ll[0]), "lon": float(end_ll[1])},
            "startTime": str(np.datetime64(start_time, "s")) + "Z",
            "departureOptimization": {"enabled": False},
            "environment": {"useGrib": True, "useCurrents": False, "allowClimatologyFallback": False},
            "route": {"boatFile": str(boat), "timeStepSeconds": int(time_step_s), "useMotor": False,
                      "maxSwellMeters": 0, "maxTrueWindKnots": 100, "maxApparentWindKnots": 100,
                      "optimizeTacking": True},
            "safety": {"mode": "gshhs", "enforce": True, "landMarginNm": float(land_margin_nm),
                       "minimumDepthM": 0}}


class OpenCPN:
    """Runs the plugin's headless mode: one OpenCPN process per route."""

    def __init__(self, exe: Path, profile=None, timeout_s: float = 300.0):
        self.exe, self.timeout = Path(exe), timeout_s
        self.profile = find_profile(self.exe, profile)
        if not (self.profile / "opencpn.ini").is_file():
            raise RuntimeError(f"no OpenCPN profile in {self.profile}: start '{self.exe} "
                               f"--configdir={self.profile}' once, enable the GRIB and Weather "
                               "Routing plugins (Options > Plugins) and close it. " + SETUP_HINT)

    def route(self, scenario: dict, grib: Path, workdir: Path) -> dict:
        """The plugin's result JSON (``status``; ``candidates[]`` with ``state``,
        ``eta``, ``distanceNm`` and ``route`` = points with ``latitudeDegrees``,
        ``longitudeDegrees``, ``timeUtc``)."""
        sc, out = workdir / "scenario.json", workdir / "result.json"
        write_json(sc, scenario, indent=1)
        out.unlink(missing_ok=True)
        args, env = headless_command(self.exe, self.profile, sc, out, grib, self.timeout)
        with _Lock(self.profile / ".sailor-opencpn.lock"):
            try:
                subprocess.run(args, cwd=self.exe.parent, env=env, timeout=self.timeout + 60,
                               capture_output=True)
            except subprocess.TimeoutExpired:
                return {"status": "failed", "failureReason": "OpenCPN did not exit"}
        if not out.is_file():
            return {"status": "failed", "failureReason": "no result file (see opencpn.log in the profile)"}
        return read_json(out)


def _utc(s) -> np.datetime64 | None:
    try:
        return np.datetime64(str(s).rstrip("Z"), "s") if s else None
    except (TypeError, ValueError):
        return None


def parse_route(res: dict, geo: MapGeo, start_time, target_xy):
    """``(xy [N, 2] km, times datetime64[s] [N])`` of the first complete candidate of a
    result, its last point moved onto the target; None if there is none. Points
    without ``timeUtc`` get times from the distance sailed, at the speed implied by
    the candidate's ``eta`` (1 m/s without one)."""
    if res.get("status") != "complete":
        return None
    for cand in res.get("candidates") or []:
        pts = cand.get("route") or []
        if cand.get("state", "complete") != "complete" or len(pts) < 2:
            continue
        xy = np.array([geo.xy(p["latitudeDegrees"], p["longitudeDegrees"]) for p in pts], float)
        xy[-1] = target_xy
        times = [_utc(p.get("timeUtc")) for p in pts]
        if any(t is None for t in times):
            d = np.r_[0.0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
            t0, eta = np.datetime64(start_time, "s"), _utc(cand.get("eta"))
            total = (eta - t0) / np.timedelta64(1, "s") if eta is not None else d[-1] * 1000.0
            frac = d / d[-1] if d[-1] > 0 else np.zeros_like(d)
            times = [t0 + np.timedelta64(int(f * total), "s") for f in frac]
        return xy, np.array(times, dtype="datetime64[s]")
    return None


def opencpn_route(ocpn: OpenCPN, grib: Path, boat: Path, workdir: Path, geo: MapGeo, start_xy,
                  start_time, target_xy, land_margin_nm: float = 0.5):
    """Like ``external.gweather_route``: ``(xy [N, 2] km, times datetime64[s], reached)``;
    the straight line to the target if the plugin finds no route."""
    sc = leg_scenario(geo.latlon(*start_xy), geo.latlon(*target_xy), start_time, boat, land_margin_nm)
    got = parse_route(ocpn.route(sc, grib, workdir), geo, start_time, target_xy)
    if got is not None:
        return got[0], got[1], True
    t0 = np.datetime64(start_time, "s")
    d = math.hypot(target_xy[0] - start_xy[0], target_xy[1] - start_xy[1])
    return (np.array([start_xy, target_xy], float),
            np.array([t0, t0 + np.timedelta64(int(d * 1000.0), "s")]), False)


@register
class OpenCPNPolicy(ExternalRoutePolicy):
    """Route to the next checkpoint with OpenCPN's Weather Routing plugin on the
    day's forecast (written as GRIB1, wind only; land from the plugin's GSHHG
    shoreline, with ``land_margin_nm``). One OpenCPN launch per route. See
    ``ExternalRoutePolicy`` for the route following."""

    name = "opencpn"

    def __init__(self, lookahead: int = 2, off_route_cells: float = 3.0, home=None, profile=None,
                 land_margin_nm: float = 0.5, timeout_s: float = 300.0):
        super().__init__(lookahead=lookahead, off_route_cells=off_route_cells)
        exe = find_opencpn(home)
        if exe is None:
            raise RuntimeError(SETUP_HINT)
        self.ocpn = OpenCPN(exe, profile, timeout_s)
        self.land_margin_nm = land_margin_nm
        self.work = Path(tempfile.mkdtemp(prefix="sailor-opencpn-"))
        self._grib_key, self._boat = None, None

    @classmethod
    def require(cls) -> None:
        exe = find_opencpn()
        if exe is None:
            raise RuntimeError(SETUP_HINT)
        OpenCPN(exe)                          # raises if the profile is not set up

    @classmethod
    def available(cls) -> bool:
        return available()

    def __del__(self):
        work = getattr(self, "work", None)
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)

    def leg(self, ctx, sim, s, fc, start, target):
        grib = self.work / "forecast.grb"
        if self._grib_key is not ctx.issue:
            write_grib1(grib, fc, self._geo)
            self._grib_key = ctx.issue
        if self._boat is None:
            self._boat = write_boat(type(sim.vessel), self.work)
        out = opencpn_route(self.ocpn, grib, self._boat, self.work, self._geo, start, sim.time,
                            target, self.land_margin_nm)
        if not out[2] and self.land_margin_nm > 0:      # e.g. starting inside the land margin
            out = opencpn_route(self.ocpn, grib, self._boat, self.work, self._geo, start, sim.time,
                                target, 0.0)
        return out
