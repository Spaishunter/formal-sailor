---
tags: [codedoc, rhplan]
source: src/planners/rhplan/extensions/pareto.py
---

# rhplan.extensions.pareto

Part of [rhplan](rhplan.md).

## Purpose

The trade-off of one window between the risk of loss, the mission time and the value (`sailor-rhplan pareto`, the Pareto plots of the benchmarks, [rhplan.extensions.benchmark](rhplan.extensions.benchmark.md)).

## Public API

`pareto_sweep(model, prog, s0, mus=None, time_weights=(0, 0.1, 0.5, 2, 5), gamma=1, step_hours=3) -> list[dict]`: one `solve_lagrange` ([rhplan.base.synth](rhplan.base.synth.md#values-and-policy)) per (μ, time weight); the points (`mu`, `time_weight`, `pr_lost`, `expected_steps`, `expected_hours`, `pr_mis`, `value`), sorted, deduplicated, with `dominated` marked over (min `pr_lost`, min `expected_steps`, max `value`). `mus` defaults to 0, 10⁻² … 10⁵ and ∞.

## Tests

The Pareto test in `tests/test_rhplan_feedback.py`. See [testing](../reference/testing.md).

## Related

[rhplan.base.synth](rhplan.base.synth.md) · [rhplan.cli](rhplan.cli.md)
