---
tags: [codedoc, mapgen]
source: src/simulator/mapgen/__init__.py
---

# mapgen

Back to [index](../README.md).

## Purpose

Map generators that need no network, for everything that sails on a map: the tests, the viewer, the planners' demos and the evaluation. Real maps come from [mapbuilder](../mapbuilder/mapbuilder.md); a generated map has the same variables and plugs in unchanged.

## Layout

| Module | Main names | Meaning |
|---|---|---|
| [mapgen.synthetic](mapgen.synthetic.md) | `synthetic_map`, `synthetic_season`, `weather_dataset` | made-up maps: a small three-day map and a long seeded season; the dataset builder the test maps share |
| [mapgen.testmaps](mapgen.testmaps.md) (folder) | `behaviour_maps()`, `BehaviourMap`, `build_all`, `eval-maps` | twelve small maps that each test one sailing behaviour (eight behaviour maps, four known-optimal benchmarks), one module per map |
| [mapgen.paths.search](mapgen.paths.search.md) | `best_path`, `risk_paths`, `informed_path`, `BestPath` | the expected best path on any map, on its true weather |
| [mapgen.paths.playback](mapgen.paths.playback.md) | `sail`, `play` | sail a best path in the engine and animate it (`eval-maps --play`) |

```bash
sailor-sim view --synthetic                         # synthetic_map
sailor-plan synth-season data/maps/synthetic_season.nc
eval-maps && eval-maps --play two_gaps              # the test maps and their expected best paths
```

## How it works

`mapgen` uses the engine (the path search samples an `Environment` and sails a `Simulation`) and `utils`; the engine no longer holds generators. Every generated map carries the attribution "synthetic data (no Open-Meteo)".

## Gotchas

- `synthetic_map` and `synthetic_season` moved here from `engine.environment`: import them from `simulator.mapgen.synthetic`.
- The test maps are byte-for-byte reproducible; the evaluation configs pin them by sha256.

## Tests

`tests/test_testmaps.py` (the test maps and their best paths); `synthetic_map` and `synthetic_season` through the engine, viewer, planner and evaluation tests.

## Related

[engine.environment](../engine/engine.environment.md) · [evaluation](../evaluation/evaluation.md) · [mapbuilder](../mapbuilder/mapbuilder.md)
