"""Reusable parts of the planners, shared by ``planner``, ``rhplan`` and the
baseline policies (the simulator's own helpers are in ``simulator.utils``).

- ``utils.forecast``: what a planner or policy sees as a forecast (perfect,
  synthetic lead-time errors, archived runs), ``ForecastSpec`` and the level (b)
  weather ``forecast_truth``.
- ``utils.geometry``: water corridors, the routing grid, clearance from land and
  distances over water.
- ``utils.mission``: ``MissionRunnerBase``, what the two planners' mission runners
  share.
- ``utils.sparse``: the models' sparse transition matrices in ``.npz`` files.
"""
