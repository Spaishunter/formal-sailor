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
| `plan MAP --scenario S.json --issue ISO [--delta D --lp --device D --coarsen]` | build and solve one window from that forecast for a drone at the base; print the rollouts (share of a model over all cells; states per step with coarsening), V_safe(s0), μ, Pr(mission), Pr(lost), the forward check, R_δ and almost-sure shares; `--lp` also solves the exact LP (small windows only). The model is the one for the base cell, so the R_δ shares count the unreachable states as unsafe |
| `run MAP --scenario S.json --out DIR [--workers 1 --levels abc --controllers rh-policy,waypoint,threshold,naive,isochrone,line-following --deltas 0.01,0.05 --mdp-runs 20 --max-missions N --device D --coarsen]` | [rhplan.pipeline](rhplan.pipeline.md) |
| `bench --out DIR [--kind all\|channel\|storm_barrier\|moving_front\|upwind --pareto]` | run the single-goal known-optimal synthetic benchmarks ([rhplan.extensions.benchmark](rhplan.extensions.benchmark.md)) |
| `pareto MAP --scenario S.json --issue ISO --out DIR [--delta D --device D]` | sweep `(mu, time_weight)` and write `pareto.csv` + `pareto.png` |

`--coarsen` switches on `coarsen` for this call without editing the scenario ([rhplan.extensions.coarse › Coarse states after the executed part](rhplan.extensions.coarse.md)).

`--naive_navigation [CONTROLLER]` (also `--naive-navigation`; on `plan`, `run` and `pareto`) sets `naive_navigation` for this call: the policy's heading actions become pointers that a naive controller sails ([rhplan.extensions.navigation](rhplan.extensions.navigation.md)). `CONTROLLER` is a class name or short name: `TackingController` (`tacking`, the default without a name), `DirectController` (`direct`), `VMGController` (`vmg`), `LineController` (`line`: line following, tacks only when more than `corridor_km` off the line). An unknown name ends the command with exit code 2 before the map is read. Put it after the map: the value is optional, so `--naive_navigation MAP` would take the map path as the name.

```bash
sailor-rhplan run data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --out data/results/rh_synthetic_nav --naive_navigation TackingController --workers 6
```

`--controllers` also takes the opt-in third-party routers `gweatherrouting` (needs `pip install -e ".[routing]"`, [baselines.external](../baselines/baselines.external.md)) and `opencpn` (needs OpenCPN, `OPENCPN_HOME` and `OPENCPN_PROFILE`, [baselines.opencpn](../baselines/baselines.opencpn.md)). `brue`, the online MCTS planner ([rhplan.extensions.brue](rhplan.extensions.brue.md)), is opt-in too and needs no setup. The list is checked before the map is read (`check_controllers`): an unknown name, or a third-party router that is not set up, ends the command with the hint and exit code 2.

```bash
sailor-rhplan plan data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --issue 2025-10-03
sailor-rhplan run data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --out data/results/rh_synthetic --workers 6 --deltas 0.005,0.02,0.05,0.2
sailor-rhplan run data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --out data/results/rh_baselines --levels c --controllers rh-policy,gweatherrouting,isochrone --workers 2 --max-missions 2
```

`--device`: `numpy`, or a PyTorch device `auto`, `cuda`, `xpu`, `mps`, `cpu` for the window-MDP rollouts ([engine.batch_torch](../engine/engine.batch_torch.md)). Default: `auto` if PyTorch and a GPU are present, else `numpy`.

To watch the planner sail: `sailor-sim view MAP --policy <run folder>` ([viewer.cli](../viewer/viewer.cli.md)).

## Tests

`test_cli_plan`; `test_cli_flag_sets_the_controller_and_refuses_unknown_names` (`tests/test_navigation.py`); `test_opencpn_is_optional_and_refused_with_the_setup_hint` (`run --controllers opencpn` without OpenCPN). See [testing](../reference/testing.md).

## Related

[rhplan.pipeline](rhplan.pipeline.md) · [planner.cli](../planner/planner.cli.md)
