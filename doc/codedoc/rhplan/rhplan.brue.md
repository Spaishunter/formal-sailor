---
tags: [codedoc, rhplan]
source: src/planners/rhplan/brue.py
---

# rhplan.brue

Part of [rhplan](rhplan.md).

## Purpose

Optional online simple-regret planner implementing **BRUE** and **BRUE(alpha)** (Feldman & Domshlak, JAIR 2014) for comparison against exact backward induction.

## Public API

| Name | Meaning |
|---|---|
| `brue_plan(model, prog, s0, n_samples=2000, mu=10.0, gamma=1.0, time_weight=0.0, alpha=0.0, t0=0, rng=None, sampler=None)` | MCTS²e rollouts with reverse round-robin switching depth `sigma` and step size `1 / n^(1 - alpha)`; returns `(best_action, q_root)` |
| `BRUEController` | closed-loop `Controller` (`name = "brue"`) registered in `rhplan.pipeline.CONTROLLERS`, with optional `V_safe` shield |

## Gotchas

- BRUE optimizes a single scalarized payoff `J - (time_weight / H) * T - mu * 1[lost]` rather than a hard chance constraint `Pr(lost) <= delta`.

## Tests

`test_brue_picks_optimal_action_and_runs_controller` in `tests/test_rhplan_feedback.py`.

## Related

[rhplan.synth](rhplan.synth.md) · [rhplan.runner](rhplan.runner.md)
