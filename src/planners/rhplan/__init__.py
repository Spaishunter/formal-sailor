"""Receding-horizon, risk-bounded planner of the updated proposal (proposal2.tex).

Each day the planner turns the forecast issued that day into a time-varying
MDP over a window of a few days, solves max Pr(mission) s.t. Pr(lost) <= delta
on its product with the checkpoint automaton, executes one day and replans.
See doc/codedoc/rhplan/rhplan.md.
"""
