---
tags: [codedoc, rhplan]
source: src/planners/rhplan/extensions/benchmark.py
---

# rhplan.extensions.benchmark

Part of [rhplan](rhplan.md).

## Purpose

Deterministic single-goal (`m = 1`) synthetic maps and `RHScenario` configurations where the optimal route or policy regime is known analytically, used to check correctness and weather sensitivity.

## Public API

| Name | Meaning |
|---|---|
| `make_channel_benchmark()` | opposing current on the direct path vs fast eastward channel (`10 <= y <= 20 km`) |
| `make_storm_barrier_benchmark(delta=0.05)` | stationary circular storm at `(0, 0)` blocking the direct path; policy detours |
| `make_moving_front_benchmark()` | storm wall for hours `0..17` clearing at hour `18`; policy waits in safe harbour then sails |
| `make_upwind_benchmark()` | steady wind dead from the goal (`90°` East); policy tacks outside the `45°` no-go cone |
| `BENCHMARKS` | dict mapping `"channel"`, `"storm_barrier"`, `"moving_front"`, `"upwind"` to their builders |
| `evaluate_benchmark(kind, out_dir=None, with_pareto=False)` | runs `synthesize`, `forward_eval`, and level (c) `rh-policy` vs `waypoint`; optionally writes `policy.png`, `tracks.png`, `pareto.png`, and `summary.json` |

## How it works

Each map is uniform or simple fields on a 13 × 13 grid of 5 km cells without land. The maps and their scenarios are the benchmark test maps of [mapgen.testmaps](../mapgen/mapgen.testmaps.md) (`bench_channel`, `bench_storm_barrier`, `bench_moving_front`, `bench_upwind`): `make_*_benchmark` returns `tm.dataset()` and `RHScenario.from_dict(tm.scenario())`. So `eval-maps` writes the same maps to `data/maps/eval/bench_*.nc`, and `eval-policy` sails them beside the other maps of `data/scenarios/eval_maps.yaml` against every baseline ([evaluation](../evaluation/evaluation.md)); `evaluate_benchmark` remains the quick first-window check.

## Tests

`test_benchmarks_follow_known_optimal_routes` in `tests/test_rhplan_feedback.py`.

## Related

[rhplan.base.synth](rhplan.base.synth.md) · [rhplan.cli](rhplan.cli.md)
