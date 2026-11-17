---
tags: [codedoc, rhplan]
source: src/simulator/rhplan/cli.py
---

# rhplan.cli

Part of [[rhplan]].

## Purpose

The `sailor-rhplan` command.

## Public API

| Subcommand | Does |
|---|---|
| `plan MAP --scenario S.json --issue ISO [--delta D --lp --device D]` | build and solve one window from that forecast; print V_safe(s0), μ, Pr(mission), Pr(lost), the forward check, R_δ and almost-sure shares; `--lp` also solves the exact LP (small windows only) |
| `run MAP --scenario S.json --out DIR [--workers 1 --levels abc --controllers rh-policy,waypoint,threshold,naive,isochrone,line-following --deltas 0.01,0.05 --mdp-runs 20 --max-missions N --device D]` | [[rhplan.pipeline]] |

```bash
sailor-rhplan plan data/maps/synthetic_season.nc --scenario scenarios/rh_synthetic.json --issue 2025-10-03
sailor-rhplan run data/maps/synthetic_season.nc --scenario scenarios/rh_synthetic.json --out results/rh_synthetic --workers 6 --deltas 0.005,0.02,0.05,0.2
```

`--device`: `numpy`, or a PyTorch device `auto`, `mps`, `cuda`, `cpu` for the window-MDP rollouts ([[planner.batch_torch]]). Default: `auto` if PyTorch and a GPU are present, else `numpy`.

To watch the planner sail: `sailor-sim view MAP --policy <run folder>` ([[viewer.cli]]).

## Tests

`test_cli_plan`. See [[testing]].

## Related

[[rhplan.pipeline]] · [[planner.cli]]
