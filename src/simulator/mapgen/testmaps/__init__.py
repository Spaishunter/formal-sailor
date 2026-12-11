"""Synthetic test maps: twelve small maps, each built to test one sailing behaviour
of a policy, one module each. ``behaviour_maps()`` lists them; ``build`` writes
the maps, their receding-horizon scenarios and an evaluation config (``eval-maps``).

=================  ==========================================================  ====================================================
map                tests                                                       good behaviour
=================  ==========================================================  ====================================================
``two_gaps``       choosing the route from the forecast: a calm moves between   north gap, south gap, south gap (departures 1, 2, 3)
                   the two gaps of a barrier
``maze``           risk sensitivity: short route with 2 turns through squalls   take the long squall-free route through the rooms
``storm_window``   timing: a storm band that no route avoids                     wait in harbour (start 1), go at once (start 2)
``upwind_channel`` beating to windward in a confined channel with wind shifts   tack inside the channel, use the shifts, run back
``reef_current``   sea room: a cross current sets the drone onto a reef        crab into the current and keep off the reef
``wind_channel``   trading time for risk: a winding safe strip, outside it      cut the bends as deep as the loss bound allows
                   wind and gusts grow with the distance from it
``storm_maze``     risk: finding the way between storm walls with gaps           slalom through the gaps
``turn_back``      replanning: a storm the departure forecast did not show      turn back, carry on, carry on (departures 1, 2, 3)
``bench_*``        the four known-optimal benchmarks of ``rhplan``: current     take the channel, detour, wait for the front, tack
                   channel, storm barrier, moving front, upwind (``bench``)
=================  ==========================================================  ====================================================

A new map is a module here with a ``behaviour_map()`` function, listed in ``MODULES``.

Opt-in maps (``OPT_IN``, not written by a plain ``eval-maps``; ``eval-maps --only NAME``):
``heavy_sea`` (wave hazard and beam seas) and ``borderline_gust`` (gusts around the damage
limit), the damage-model terms the twelve maps leave untested.
"""

from __future__ import annotations

from . import (bench_channel, bench_moving_front, bench_storm_barrier, bench_upwind, borderline_gust,
               heavy_sea, maze, reef_current, storm_maze, storm_window, turn_back, two_gaps, upwind_channel, wind_channel)
from .base import BehaviourMap, behaviour_map_name

MODULES = (two_gaps, maze, storm_window, upwind_channel, reef_current, wind_channel, storm_maze, turn_back,
           bench_channel, bench_storm_barrier, bench_moving_front, bench_upwind)
#: opt-in maps: only with ``eval-maps --only`` (``behaviour_maps(opt_in=True)``)
OPT_IN = (heavy_sea, borderline_gust)

__all__ = ["BehaviourMap", "MODULES", "OPT_IN", "behaviour_map_name", "behaviour_maps"]


def behaviour_maps(opt_in: bool = False) -> list[BehaviourMap]:
    """Every test map, in the order of ``MODULES``; with ``opt_in`` the ``OPT_IN`` maps after them."""
    return [m.behaviour_map() for m in MODULES + (OPT_IN if opt_in else ())]
