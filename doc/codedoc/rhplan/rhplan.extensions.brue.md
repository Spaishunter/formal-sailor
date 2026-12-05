---
tags: [codedoc, rhplan]
source: src/planners/rhplan/extensions/brue.py
---

# rhplan.extensions.brue

Part of [rhplan](rhplan.md).

## Purpose

Optional online simple-regret planner implementing **BRUE** and **BRUE(alpha)** (Feldman & Domshlak, JAIR 2014) for comparison against exact backward induction.

## Public API

| Name | Meaning |
|---|---|
| `brue_plan(model, prog, s0, n_samples=2000, mu=10.0, gamma=1.0, time_weight=0.0, alpha=0.0, t0=0, rng=None, sampler=None)` | MCTS²e rollouts with reverse round-robin switching depth `sigma` and step size `1 / n^(1 - alpha)`; returns `(best_action, q_root)` |
| `BRUEPolicy(n_samples=2000, mu=10, alpha=0, shield=True, seed=0)` | closed-loop policy (`brue`), a child of `MDPPolicy` ([rhplan.base.policy](rhplan.base.policy.md)) registered in `POLICIES` (so in `--controllers`), not a baseline. Each replan solves V_safe on the day's window: below 1 − δ it aborts (logged) and follows π_safe; otherwise it plans each boundary with `brue_plan`, following π_safe outside R_δ when `shield` |

## Gotchas

- BRUE optimizes a single scalarized payoff `J - (time_weight / H) * T - mu * 1[lost]` rather than a hard chance constraint `Pr(lost) <= delta`.

## Tests

`test_brue_picks_optimal_action_and_runs_its_policy` in `tests/test_rhplan_feedback.py`.

## Related

[rhplan.base.synth](rhplan.base.synth.md) · [rhplan.base.policy](rhplan.base.policy.md) · [rhplan.base.runner](rhplan.base.runner.md)
