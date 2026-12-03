---
tags: [codedoc, rhplan]
source: src/planners/rhplan/cli.py
---

# rhplan.cli

Part of [rhplan](rhplan.md).

## Purpose

The `sailor-rhplan` command.

## Public API

| Subcommand | Does |
|---|---|
| `plan MAP --scenario S.json --issue ISO [--delta D --lp --device D --coarsen]` | build and solve one window from that forecast for a drone at the base; print the rollouts (share of the full model; states per step with coarsening), V_safe(s0), μ, Pr(mission), Pr(lost), the forward check, R_δ and almost-sure shares; `--lp` also solves the exact LP (small windows only). With `reachable_only` or `coarsen` the model is the one for the base cell, so the R_δ shares count the unreachable states as unsafe |
| `run MAP --scenario S.json --out DIR [--workers 1 --levels abc --controllers rh-policy,waypoint,threshold,naive,isochrone,line-following --deltas 0.01,0.05 --mdp-runs 20 --max-missions N --device D --coarsen]` | [rhplan.pipeline](rhplan.pipeline.md) |
| `bench --out DIR [--kind all\|channel\|storm_barrier\|moving_front\|upwind --pareto]` | run the single-goal known-optimal synthetic benchmarks ([rhplan.benchmark](rhplan.benchmark.md)) |
| `pareto MAP --scenario S.json --issue ISO --out DIR [--delta D --device D]` | sweep `(mu, time_weight)` and write `pareto.csv` + `pareto.png` |

`--coarsen` switches on `coarsen` for this call without editing the scenario ([rhplan.abstraction › Coarse states after the executed part](rhplan.abstraction.md#coarse-states-after-the-executed-part)).


```bash
sailor-rhplan plan data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --issue 2025-10-03
sailor-rhplan run data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --out data/results/rh_synthetic --workers 6 --deltas 0.005,0.02,0.05,0.2
```

`--device`: `numpy`, or a PyTorch device `auto`, `cuda`, `xpu`, `mps`, `cpu` for the window-MDP rollouts ([engine.batch_torch](../engine/engine.batch_torch.md)). Default: `auto` if PyTorch and a GPU are present, else `numpy`.

To watch the planner sail: `sailor-sim view MAP --policy <run folder>` ([viewer.cli](../viewer/viewer.cli.md)).

## Tests

`test_cli_plan`. See [testing](../reference/testing.md).

## Related

[rhplan.pipeline](rhplan.pipeline.md) · [planner.cli](../planner/planner.cli.md)
