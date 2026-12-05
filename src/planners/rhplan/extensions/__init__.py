"""Optional extensions of the receding-horizon planner (doc/codedoc/rhplan/rhplan.md#modules).

- ``coarse``: coarse states after the executed part (scenario key ``coarsen``)
- ``lp``: the exact randomised optimum of a window (``method: "lp"``)
- ``pareto``: the risk / time / value trade-off of a window
- ``brue``: ``BRUEPolicy``, online simple-regret planning on the window MDP
- ``benchmark``: single-goal maps with a known optimum
"""
