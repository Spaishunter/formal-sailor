"""Baseline policies, and ``Policy``, the parent of every policy.

- ``baselines.base``: ``Policy`` (the parent of every policy, the planners'
  own included), ``State``, ``Context`` and the registry ``POLICIES``.
- the baseline policies, each a child of ``Policy``:

  - ``waypoint``: ``WaypointPolicy``, ``ThresholdPolicy``
  - ``course``: ``CoursePolicy`` (steers its own course, land checks) and
    its child ``NaivePolicy``
  - ``routing``: ``RouteFollowingPolicy``, ``IsochronePolicy``,
    ``LineFollowingPolicy``
  - ``external``: ``ExternalRoutePolicy``, ``GWeatherRoutingPolicy``
  - ``opencpn``: ``OpenCPNPolicy``

``POLICIES`` maps the names the command lines use (``waypoint``, ``naive``,
...) to the classes, ``BASELINES`` lists the baseline names in order;
``import planners.baselines`` fills both. Forecasts and geometry are in
``planners.utils``.
"""

from __future__ import annotations

from .base import BASELINES, POLICIES, Context, Policy, State, make_policy, register  # noqa: F401
from . import waypoint, course, routing, external, opencpn  # noqa: F401,E402  (they register, in this order)
