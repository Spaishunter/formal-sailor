"""Published third-party weather routers as comparison controllers.

- ``GWeatherRoutingController`` (``gweatherrouting``): the routing library of
  GWeatherRouting (Davide Gessa, PyPI ``weatherrouting``, GPL-3), the isochrone
  router ``LinearBestIsoRouter`` that the GWeatherRouting desktop app uses. It
  gets the same daily forecast as our planner (wind only: the library has no
  waves or currents), our water mask as point and line validity, and the
  vessel's polar written out as a ``.pol`` file. The route is sailed with the
  steering of ``IsochroneController`` (pure pursuit, crab angle, beating when
  the wind differs from the forecast), which this class extends.

The library is an optional extra (``pip install -e ".[routing]"``). It is
imported only when a route is computed; ``available()`` says whether it can be.
None of its code is copied here.

Units at the library's interface (checked in its source, version 0.2.3):
``get_wind_at(t, lat, lon)`` returns (TWD in degrees, where the wind comes
from; TWS in m/s), the router converts TWS to knots before it reads the polar;
the polar file is TWA rows (degrees) by TWS columns (knots) of boat speed in
knots; distances (``min_increase``) are nautical miles.
"""

from __future__ import annotations

import io
import math
from datetime import datetime

import numpy as np

from simulator.engine.simulation import Simulation
from ..planner.scenario import ResolvedScenario
from .routing import IsochroneController, segment_clear
from .runner import Context, State

MPS_TO_KN = 3600.0 / 1852.0
KM_PER_NM = 1.852
EXTRA_HINT = ('the "gweatherrouting" baseline needs the weatherrouting package: '
              'pip install -e ".[routing]" (or: uv pip install weatherrouting)')


def available() -> bool:
    """True if the ``weatherrouting`` package can be imported."""
    try:
        _require()
    except ImportError:
        return False
    return True


def _require():
    try:
        import warnings
        with warnings.catch_warnings():       # latlon3 has an invalid escape in a regex
            warnings.simplefilter("ignore", SyntaxWarning)
            import weatherrouting
    except ImportError as e:
        raise ImportError(EXTRA_HINT) from e
    return weatherrouting


# --- the polar --------------------------------------------------------------------------
def polar_text(vessel_cls, tws_kn=None, twa_deg=None) -> str:
    """The vessel's flat-water polar (``Vessel.polar_speed``, undamaged, no waves) as a
    ``.pol`` table: a header ``TWA\\TWS`` with the wind speeds (knots), then one row
    per true wind angle (degrees) with the boat speeds (knots), tab-separated. The
    angles include the edge of the no-go cone on both sides, so the step from 0 to
    sailing speed is not smeared over 5 degrees."""
    v = vessel_cls(heading_deg=0.0)
    tws_kn = np.arange(0.0, 52.0, 2.0) if tws_kn is None else np.asarray(tws_kn, float)
    if twa_deg is None:
        p = v.pointing_angle_deg
        twa_deg = np.unique(np.r_[np.arange(0.0, 181.0, 5.0), p - 0.1, p])
    lines = ["TWA\\TWS\t" + "\t".join(f"{w:g}" for w in tws_kn)]
    for a in twa_deg:
        sp = [v.polar_speed(float(a), w / MPS_TO_KN) * MPS_TO_KN for w in tws_kn]
        lines.append(f"{a:g}\t" + "\t".join(f"{s:.3f}" for s in sp))
    return "\n".join(lines) + "\n"


def write_polar(vessel_cls, path) -> None:
    """Write ``polar_text(vessel_cls)`` to ``path`` (a ``.pol`` file other routers read too)."""
    with open(path, "w", newline="\n") as f:
        f.write(polar_text(vessel_cls))


# --- map geometry -----------------------------------------------------------------------
class MapGeo:
    """km on the map's grid <-> lat/lon, with the map's own projection (AEQD about
    ``grid_centre_lat/lon``, see ``mapbuilder.grid.GridSpec``). Synthetic maps sit at
    (0, 0)."""

    def __init__(self, env):
        from simulator.mapbuilder.grid import GridSpec
        a = env.ds.attrs
        self.grid = GridSpec(float(a.get("grid_centre_lat", 0.0)), float(a.get("grid_centre_lon", 0.0)),
                             env.cell_km, int(env.x_km.size))

    def latlon(self, x_km: float, y_km: float) -> tuple[float, float]:
        lat, lon = self.grid.unproject(x_km, y_km)
        return float(lat), float(lon)

    def xy(self, lat: float, lon: float) -> tuple[float, float]:
        x, y = self.grid.project(lat, lon)
        return float(x), float(y)


class ForecastWind:
    """The forecast as the library's ``Grib``: ``get_wind_at(t, lat, lon)`` ->
    (TWD deg, TWS m/s), None off the map. Past the forecast's last step the wind
    stays at that step (as in ``isochrone_route``)."""

    def __init__(self, fc_env, geo: MapGeo):
        self.fc, self.geo = fc_env, geo
        self.t0 = fc_env.times[0].astype("datetime64[us]").item()
        self.half = fc_env.half_extent_km

    def get_wind_at(self, t: datetime, lat: float, lon: float):
        x, y = self.geo.xy(lat, lon)
        if abs(x) > self.half or abs(y) > self.half:
            return None
        s = self.fc.sample((t - self.t0).total_seconds(), x, y)
        return s.wind_from_deg, s.wind_speed


# --- one route ----------------------------------------------------------------------------
def _backtrack(isochrones, end) -> list:
    """Isopoints from the start to the point of the last non-empty isochrone closest
    to ``end`` (the library's ``get_current_best_path`` fails on an empty one)."""
    for k in range(len(isochrones) - 1, -1, -1):
        if isochrones[k]:
            break
    else:
        return []
    p = min(isochrones[k], key=lambda q: q.point_distance(end))
    path = [p]
    for j in range(k - 1, -1, -1):
        path.append(isochrones[j][path[-1].prev_idx])
    return path[::-1]


def gweather_route(fc_env, rs: ResolvedScenario, env, vessel_cls, start_xy, start_time,
                   target_xy, step_hours: float = 1.0, max_hours: float = 240.0,
                   reach_km: float | None = None, land_margin_km: float | None = None,
                   geo: MapGeo | None = None):
    """Route from ``start_xy`` at ``start_time`` to ``target_xy`` (km) with the
    library's ``LinearBestIsoRouter`` on the wind of ``fc_env``. Points must be water
    cells at least half a cell inside the map; each isochrone segment needs a water
    corridor of half-width ``land_margin_km`` (default half a cell). The leg ends
    when an isochrone point is within ``reach_km`` (default one cell; the library's
    ``min_increase``) of the target and the line to it is valid.

    Returns ``(xy [N, 2] km, times datetime64[s] [N], reached)``: the isochrone
    points of the route, then the target. If the target is not reached within
    ``max_hours`` (or the isochrones die out), the route goes to the point closest
    to it, then straight on to the target, and ``reached`` is False."""
    wr = _require()
    geo = geo or MapGeo(env)
    c = env.cell_km
    half = env.half_extent_km - c / 2
    margin = c / 2 if land_margin_km is None else land_margin_km
    reach_nm = (c if reach_km is None else reach_km) / KM_PER_NM

    def point_ok(lat, lon) -> bool:
        x, y = geo.xy(lat, lon)
        if abs(x) > half or abs(y) > half:
            return False
        iy, ix, _ = env.cell_of(x, y)
        return bool(rs.water[iy, ix])

    def line_ok(lat1, lon1, lat2, lon2) -> bool:
        return segment_clear(rs, env, geo.xy(lat1, lon1), geo.xy(lat2, lon2), margin)

    polar = wr.Polar("", f=io.StringIO(polar_text(vessel_cls)))
    t0 = np.datetime64(start_time, "us").item()
    end = geo.latlon(*target_xy)
    r = wr.Routing(wr.list_routing_algorithms()[0]["class"], polar, [end], ForecastWind(fc_env, geo),
                   t0, start_position=geo.latlon(*start_xy),
                   point_validity=point_ok, line_validity=line_ok)
    # a class-level parameter of the router (shared by every router in this process)
    r.algorithm.set_param_value("min_increase", reach_nm)
    res, reached = None, False
    for _ in range(int(math.ceil(max_hours / step_hours))):
        res = r.step(timedelta=step_hours)
        if r.wp >= len(r.track):            # the library moved past the (only) waypoint
            reached = True
            break
        if not res.isochrones or not res.isochrones[-1]:
            break
    pts = (list(res.path) if reached else _backtrack(res.isochrones, end)) if res else []
    xy = [geo.xy(*p.pos) for p in pts] or [tuple(start_xy)]
    times = [np.datetime64(p.time, "s") for p in pts] or [np.datetime64(t0, "s")]
    # to the target itself (the library stops within min_increase of it)
    speeds = [p.speed / MPS_TO_KN for p in pts[1:] if p.speed > 0]   # knots -> m/s
    sog = float(np.mean(speeds)) if speeds else 1.0
    d = math.hypot(target_xy[0] - xy[-1][0], target_xy[1] - xy[-1][1])
    xy.append(tuple(target_xy))
    times.append(times[-1] + np.timedelta64(int(d * 1000.0 / sog), "s"))
    return np.array(xy, float), np.array(times), reached


def densify(xy: np.ndarray, times: np.ndarray, spacing_km: float):
    """Points every ``spacing_km`` (at most) along the polyline, with linear times,
    so pure pursuit and the off-route check see the route as the isochrone
    controller sees its cells."""
    out, tout = [xy[0]], [times[0]]
    for i in range(len(xy) - 1):
        d = float(np.hypot(*(xy[i + 1] - xy[i])))
        n = max(1, int(math.ceil(d / spacing_km)))
        dt = times[i + 1] - times[i]
        for j in range(1, n + 1):
            out.append(xy[i] + (xy[i + 1] - xy[i]) * j / n)
            tout.append(times[i] + dt * j // n)
    return np.array(out), np.array(tout)


class ExternalRouteController(IsochroneController):
    """Base of the third-party routers: ``leg()`` gives a route (km points, times,
    reached) from the drone to the next checkpoint on the day's forecast; it is
    sailed with ``IsochroneController.act``: pure pursuit ``lookahead`` route
    points ahead (one point per cell), crab angle into the current, beating when
    the recorded wind makes the course unsailable. Re-routes on each new
    forecast issue, at each checkpoint, and when the drone is more than
    ``off_route_cells`` from the route. A route that does not reach the
    checkpoint goes to its closest point, then straight on (``reached`` False)."""

    def __init__(self, lookahead: int = 2, off_route_cells: float = 3.0):
        super().__init__(lookahead=lookahead, off_route_cells=off_route_cells, land_margin_cells=0.0)
        self._geo = None
        self.routes = 0
        self.reached = False

    def leg(self, ctx: Context, sim: Simulation, s: State, fc, start, target):
        raise NotImplementedError

    def _route(self, ctx: Context, sim: Simulation, s: State) -> None:
        fc = ctx.forecast_env()
        self._table_key = ctx.issue            # what IsochroneController.act checks for a new issue
        if self._geo is None or self._geo.grid.cell_km != sim.env.cell_km:
            self._geo = MapGeo(sim.env)
        xy, times, ok = self.leg(ctx, sim, s, fc, (sim.x_km, sim.y_km), tuple(ctx.sc.checkpoints[s.k]))
        self.routes += 1
        self.route, t = densify(xy, times, sim.env.cell_km)
        self.times = (t - np.datetime64(sim.time, "s")) / np.timedelta64(1, "s")
        self.pi, self.route_k = 0, s.k
        self.reached = ok
        self.eta_h = float(self.times[-1]) / 3600.0 if ok else float("inf")


class GWeatherRoutingController(ExternalRouteController):
    """Route to the next checkpoint with GWeatherRouting's isochrone router
    (``gweather_route``) on the day's forecast, wind only. Ignores waves,
    currents and the risk of damage. See ``ExternalRouteController``."""

    name = "gweatherrouting"

    def __init__(self, lookahead: int = 2, off_route_cells: float = 3.0, step_hours: float = 1.0,
                 max_hours: float | None = None, reach_cells: float = 1.0,
                 land_margin_cells: float = 0.5):
        super().__init__(lookahead=lookahead, off_route_cells=off_route_cells)
        _require()
        self.step_h, self.max_h = step_hours, max_hours
        self.reach_cells, self.land_cells = reach_cells, land_margin_cells

    def leg(self, ctx, sim, s, fc, start, target):
        c = sim.env.cell_km
        kw = dict(step_hours=self.step_h, max_hours=self.max_h or 24.0 * ctx.sc.max_days,
                  reach_km=self.reach_cells * c, geo=self._geo)
        out = gweather_route(fc, ctx.rs, sim.env, type(sim.vessel), start, sim.time, target,
                             land_margin_km=self.land_cells * c, **kw)
        if len(out[0]) <= 2 and self.land_cells > 0:   # no isochrone at all, e.g. next to land: no margin
            out = gweather_route(fc, ctx.rs, sim.env, type(sim.vessel), start, sim.time, target,
                                 land_margin_km=0.0, **kw)
        return out
