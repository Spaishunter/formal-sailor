"""What the four benchmark maps share (``bench_channel``, ``bench_storm_barrier``,
``bench_moving_front``, ``bench_upwind``): the known-optimal single-goal maps of
``planners.rhplan.extensions.benchmark``, written as test maps so ``eval-policy``
sails them like the others.

13 x 13 open-water cells of 5 km, the base 20 km west of the centre and one
checkpoint 20 km east of it, one departure. The fields are set directly (waves
included, not a wind sea), as the benchmarks always had them, and the scenario
keeps the benchmarks' planner (perfect forecast, 2 rollouts per cell side), so
their optimum stays known.
"""

from __future__ import annotations

import numpy as np

from ...utils.angles import direction_to_uv
from .base import START, BehaviourMap

# base (-20, 0) km and checkpoint (20, 0) km on the 13-cell axis -30 .. 30 km
LAYOUT = ["............."] * 6 + ["..B.......1.."] + ["............."] * 6

# the benchmarks' planner: a perfect forecast, so seeds differ only in the damage draws
BENCH_PLANNER = dict(checkpoint_pass_km=1.0, step_hours=3, window_days=2, replan_hours=24,
                     n_headings=8, samples_side=2, delta=0.05, forecast={"kind": "perfect"})


def fields(tt: np.ndarray, size: int, wind_speed, wind_from_deg, wind_gusts, wave_height,
           wave_from_deg, current_u, current_v) -> dict:
    """Every weather variable of a benchmark map, broadcast to ``[t, y, x]``."""
    shape = (tt.size, size, size)
    ws, wd = (np.broadcast_to(np.asarray(v, np.float32), shape) for v in (wind_speed, wind_from_deg))
    wind_u, wind_v = direction_to_uv(ws, wd, "from")
    return {"wind_speed": ws, "wind_direction": wd, "wind_u": wind_u, "wind_v": wind_v,
            "wind_gusts": wind_gusts, "wave_height": wave_height, "wave_direction": wave_from_deg,
            "wave_period": 5.0, "swell_height": 0.0, "swell_direction": wave_from_deg,
            "swell_period": 8.0, "current_u": current_u, "current_v": current_v}


def bench_map(name: str, purpose: str, expected: str, weather, max_wait_h: float = 0.0,
              **planner) -> BehaviourMap:
    """A benchmark map: one departure at ``START``, a 3-day mission, the benchmark planner
    with ``planner`` laid over it."""
    return BehaviourMap(name, purpose, expected, LAYOUT, 3, [START], weather, seeds="0..9",
                        cases=[expected], max_wait_h=max_wait_h, planner={**BENCH_PLANNER, **planner},
                        raw=True)
