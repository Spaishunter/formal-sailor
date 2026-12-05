---
tags: [codedoc, planner]
source: src/planners/planner/estimate.py
---

# planner.estimate

Part of [planner](planner.md).

## Purpose

Monte Carlo estimate of the motion-and-damage kernel P_CD(c', d' | c, d, a, w), stored as one sparse matrix per weather state.

## Public API

### estimate

`estimate(env, rs, states, train, chain, n_samples=100, seed=0, vessel=None, collect_support=False, min_starts=5, chunk=300_000, log=print) -> TransitionModel`

For every weather state w, action a (K headings, then wait), damage level d and water cell c: `n_samples` runs of Δ hours with [engine.batch](../engine/engine.batch.md), each from a uniform random point in c at a random training hour in state w, replaying the real conditions from there.

### TransitionModel

| Member | Meaning |
|---|---|
| `T[w]` | CSR, rows `(a · 4 + d) · C + c`, columns `d' · C + c'` and a last column for *lost*; rows sum to 1 |
| `P_W`, `n_w`, `n_cells`, `base`, `headings_deg`, `step_hours` | model data |
| `n_actions` | K + 1 moving actions (dock is added by the solver) |
| `support` | optional bool CSR per state: possible outcomes, for [planner.solve › Checks and the almost-sure region](planner.solve.md#checks-and-the-almost-sure-region) |
| `observed` | state had training data |
| `meta` | samples, seed, vessel, λ0, outcome shares per state, notes, seconds |
| `row(a, d, c)`, `outcome(col)`, `lost_col` | index helpers |
| `save(path)`, `TransitionModel.load(path)` | `.npz` (matrices through [planners.utils.sparse](../planners-utils/planners.utils.sparse.md)) |

## How it works

- d' is the damage at the end of the step, so it is 0 whenever the step ends in the base cell (repair), and a step that reaches damage 1, leaves the map or enters a non-water cell goes to *lost*.
- A weather state with fewer than `min_starts` usable start hours draws from all states of the same level; a level with none borrows the nearest observed level, worse first. Both are recorded in `meta["notes"]`.
- `collect_support=True` adds, for paths with a positive weather hazard, the outcome one damage level worse. The sampled outcomes alone would miss rare damage, which matters for an almost-sure analysis.

## Gotchas

- Cost is `n_w · (K + 1) · 4 · C · n_samples` runs of `Δ / dt_s` steps. 360 cells, 3 states, 100 samples: about 4 minutes with 8 headings, 7 minutes with 16 (6 workers). Real cell counts (≈ 850 for 30 × 30 off Florida) scale linearly; with 4 wind sectors, × 4.
- Estimates are only as good as the training period: a storm state seen in a few hours gives a noisy P_CD.

## Tests

`test_estimated_rows_are_distributions`, the save/load round trip in `test_synthesis_meets_the_constraint_exactly`. See [testing](../reference/testing.md).

## Related

[planner.weather](planner.weather.md) · [planner.solve](planner.solve.md)
