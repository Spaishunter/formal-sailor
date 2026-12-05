"""Receding-horizon, risk-bounded planner of the updated proposal (proposal2.tex).

Each day the planner turns the forecast issued that day into a time-varying
MDP over a window of a few days, solves max Pr(mission) s.t. Pr(lost) <= delta
on its product with the checkpoint automaton, executes one day and replans.

- ``rhplan.base``: the planner itself. The window MDP is built over the states
  reachable from the drone's cell only (``abstraction``), solved with the
  safety values, the shield and the Lagrangian bisection (``synth``), cached
  per issue time and cell (``planner``), sailed by ``RHPolicy`` (``policy``)
  in the receding-horizon loop (``runner``).
- ``rhplan.extensions``: optional parts on top: coarse states after the
  executed part (``coarse``), the exact LP (``lp``), the Pareto sweep
  (``pareto``), the online planner BRUE (``brue``), the known-optimal
  benchmarks (``benchmark``).
- ``cli``, ``pipeline``, ``view``, ``figures``: ``sailor-rhplan``, the
  evaluation at levels a, b, c, the viewer source, the figures.

The comparison policies and the forecasts are shared: ``planners.baselines``.
See doc/codedoc/rhplan/rhplan.md.
"""
