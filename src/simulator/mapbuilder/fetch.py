"""Batched, cached, rate-limited Open-Meteo client.

* Every raw response is cached forever in a SQLite file (requests-cache), keyed
  by the full request URL. Rebuilding the same map therefore makes zero network
  calls.
* Requests are retried with exponential backoff on 429 and 5xx, honouring
  ``Retry-After``.
* Uncached requests are paced with a sliding-window budget measured in
  Open-Meteo "weighted calls" (see ``request_weight``).
"""

from __future__ import annotations

import json
import math
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

import numpy as np
import requests
import requests_cache
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .grid import GridSpec, wrap_lon
from .sources import Source

DEFAULT_BATCH_SIZE = 100  # locations per HTTP request
USER_AGENT = "formal-sailor-mapbuilder/0.1 (course project)"

# Free tier: 600 / min, 5 000 / h, 10 000 / day. We stay at half of each.
DEFAULT_BUDGET = {"minute": 300.0, "hour": 2500.0, "day": 5000.0}


class OpenMeteoError(RuntimeError):
    pass


class BudgetExceeded(RuntimeError):
    pass


# --- weights ----------------------------------------------------------------
def request_weight(n_locations: int, n_days: int, n_variables: int) -> float:
    """Open-Meteo call weight: locations x days/14 x variables/10.

    Each location counts at least as one call (Open-Meteo confirmed that 1 and
    7 days weigh the same), so the day and variable factors are floored at 1.
    """
    return n_locations * max(1.0, n_days / 14.0) * max(1.0, n_variables / 10.0)


# --- session ------------------------------------------------------------------
def make_session(cache_path: str | Path) -> requests_cache.CachedSession:
    cache_path = Path(cache_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    session = requests_cache.CachedSession(
        str(cache_path),
        backend="sqlite",
        expire_after=requests_cache.NEVER_EXPIRE,
        allowable_codes=(200,),
        allowable_methods=("GET",),
    )
    retry = Retry(
        total=6,
        backoff_factor=2.0,  # 2, 4, 8, 16, 32 s ... covers the per-minute window
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers["User-Agent"] = USER_AGENT
    return session


class RateLimiter:
    """Sliding-window limiter over weighted calls."""

    WINDOWS = {"minute": 60.0, "hour": 3600.0, "day": 86400.0}

    def __init__(self, budget: dict[str, float] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.budget = dict(DEFAULT_BUDGET if budget is None else budget)
        self.clock, self.sleep = clock, sleep
        self.events: deque[tuple[float, float]] = deque()

    def acquire(self, weight: float) -> None:
        for name, limit in self.budget.items():
            if weight > limit:
                raise BudgetExceeded(
                    f"one request weighs {weight:.0f} calls, more than the per-{name} "
                    f"budget of {limit:.0f}; use a smaller batch size"
                )
        while True:
            now = self.clock()
            while self.events and now - self.events[0][0] > self.WINDOWS["day"]:
                self.events.popleft()
            wait = 0.0
            for name, limit in self.budget.items():
                window = self.WINDOWS[name]
                recent = [(t, w) for t, w in self.events if now - t < window]
                used = sum(w for _, w in recent)
                if used + weight > limit:
                    # wait until enough old events leave this window
                    excess = used + weight - limit
                    for t, w in recent:
                        excess -= w
                        if excess <= 0:
                            wait = max(wait, window - (now - t) + 0.01)
                            break
            if wait <= 0:
                self.events.append((now, weight))
                return
            self.sleep(wait)


# --- plans ------------------------------------------------------------------
@dataclass
class Batch:
    params: dict
    n_locations: int
    weight: float
    cached: bool = False


@dataclass
class SourcePlan:
    source: Source
    lat: np.ndarray  # requested lattice nodes
    lon: np.ndarray
    start: date
    end: date
    batches: list[Batch] = field(default_factory=list)

    @property
    def n_requests(self) -> int:
        return len(self.batches)

    @property
    def n_cached(self) -> int:
        return sum(b.cached for b in self.batches)

    @property
    def weight(self) -> float:
        return sum(b.weight for b in self.batches)

    @property
    def uncached_weight(self) -> float:
        return sum(b.weight for b in self.batches if not b.cached)


def _fmt(values) -> str:
    return ",".join(f"{v:.5f}" for v in values)


def plan_source(source: Source, grid: GridSpec, start: date, end: date,
                batch_size: int = DEFAULT_BATCH_SIZE) -> SourcePlan:
    lat_min, lat_max, lon_min, lon_max = grid.bbox
    lat, lon = source.lattice(lat_min, lat_max, lon_min, lon_max)
    lon = wrap_lon(lon)
    plan = SourcePlan(source, lat, lon, start, end)
    n_days = (end - start).days + 1
    hourly = ",".join(v.api_name for v in source.variables)
    for i in range(0, len(lat), batch_size):
        la, lo = lat[i:i + batch_size], lon[i:i + batch_size]
        params = {
            "latitude": _fmt(la),
            "longitude": _fmt(lo),
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "hourly": hourly,
            "models": source.model,
            "timezone": "GMT",
            **source.extra_params,
        }
        plan.batches.append(Batch(params, len(la), request_weight(len(la), n_days, len(source.variables))))
    return plan


def mark_cached(plan: SourcePlan, session: requests.Session) -> None:
    cache = getattr(session, "cache", None)
    if cache is None:
        return
    for b in plan.batches:
        req = requests.Request("GET", plan.source.endpoint, params=b.params)
        b.cached = bool(cache.contains(request=session.prepare_request(req)))


# --- fetching ---------------------------------------------------------------
@dataclass
class RawField:
    """Hourly source data at the native nodes actually returned by the API."""

    source: Source
    times: np.ndarray  # datetime64[h], [T]
    lat: np.ndarray  # [P]
    lon: np.ndarray  # [P]
    values: dict[str, np.ndarray]  # output var name -> [T, P] float (NaN = missing)
    fetched_at: list[str]  # ISO timestamps of the raw responses


def _get(session: requests.Session, url: str, params: dict) -> tuple[list, str]:
    resp = session.get(url, params=params, timeout=120)
    if resp.status_code != 200:
        try:
            reason = resp.json().get("reason", resp.text)
        except ValueError:
            reason = resp.text
        raise OpenMeteoError(f"{url} returned HTTP {resp.status_code}: {reason}")
    data = resp.json()
    if isinstance(data, dict):
        data = [data]
    created = getattr(resp, "created_at", None)
    stamp = (created or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
    return data, stamp


def fetch_source(plan: SourcePlan, session: requests.Session, limiter: RateLimiter,
                 log: Callable[[str], None] = print) -> RawField:
    src = plan.source
    series: dict[tuple[float, float], dict[str, list]] = {}
    times = None
    stamps = []
    n_new = 0
    for i, b in enumerate(plan.batches):
        if not b.cached:
            limiter.acquire(b.weight)
        data, stamp = _get(session, src.endpoint, b.params)
        stamps.append(stamp)
        if not b.cached:
            n_new += 1
            log(f"  {src.key}: request {i + 1}/{plan.n_requests} ({b.n_locations} locations) done")
        if len(data) != b.n_locations:
            raise OpenMeteoError(
                f"{src.key}: expected {b.n_locations} locations in response, got {len(data)}"
            )
        for loc in data:
            hourly = loc["hourly"]
            t = np.array(hourly["time"], dtype="datetime64[h]")
            if times is None:
                times = t
            elif not np.array_equal(times, t):
                raise OpenMeteoError(f"{src.key}: inconsistent time axes between locations")
            key = (round(loc["latitude"], 5), round(loc["longitude"], 5))
            if key in series:
                continue  # two requested points snapped to the same native node
            series[key] = {v.name: hourly[v.api_name] for v in src.variables}
    if times is None:
        raise OpenMeteoError(f"{src.key}: no data returned")
    keys = list(series)
    values = {
        v.name: np.array(
            [[np.nan if x is None else x for x in series[k][v.name]] for k in keys], dtype=float
        ).T
        for v in src.variables
    }
    return RawField(
        source=src,
        times=times,
        lat=np.array([k[0] for k in keys]),
        lon=np.array([k[1] for k in keys]),
        values=values,
        fetched_at=stamps,
    )


def summarize_stamps(stamps: list[str]) -> str:
    if not stamps:
        return ""
    s = sorted(stamps)
    return s[0] if s[0] == s[-1] else f"{s[0]} .. {s[-1]}"


def eta_minutes(weight: float, budget: dict[str, float]) -> float:
    """Rough lower bound on pacing time for ``weight`` uncached calls."""
    if weight <= 0:
        return 0.0
    per_min = budget.get("minute", math.inf)
    per_hour = budget.get("hour", math.inf)
    return max((weight / per_min) - 1, 0) + max((weight / per_hour) - 1, 0) * 60


def dumps(obj) -> str:
    return json.dumps(obj, sort_keys=True, default=str)
