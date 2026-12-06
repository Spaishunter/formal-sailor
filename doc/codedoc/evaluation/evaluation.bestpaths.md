---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/bestpaths.py
---

# evaluation.bestpaths

Part of [evaluation](evaluation.md).

## Purpose

The expected best path of every departure the evaluation sails on a test map (the eight behaviour maps and the four benchmarks of [mapgen.testmaps](../mapgen/mapgen.testmaps.md)): the time an ideal sailor with the true weather needs. The report measures the policy's time against it and draws it into route view (a).

## Public API

| Name | Meaning |
|---|---|
| `BestPaths(cfg, folder, cache=None, log=print)` | the stage on an [EvalFolder](evaluation.folder.md) whose maps are resolved; `cache` default `_bestpaths` beside the output folder (`data/results/eval/_bestpaths`) |
| `BestPaths.run() -> {map id: {start: {hours, wait_h, events, xy}}}` | the paths, also written to `out/bestpaths.json`; `hours` None = no safe route fits in the time limit |

## How it works

A config map is a test map when its id is the name of a `BehaviourMap` and the map file was built from it (`mapgen.testmaps.behaviour_map_name`, which reads the title `formal-sailor test map <id> [hash]`). For each departure of the preset's runs it calls `BehaviourMap.best_path(env, start)` ([mapgen.paths.search](../mapgen/mapgen.paths.search.md): `best_path`, `risk_path` with the map's `delta`, or `informed_path` with its `belief`). Each result is cached as `<sha256[:16]>_<start>.json`, so a changed map gets new paths and a review pays for a search once. Melissa and other maps without a test map are skipped.

## Gotchas

- The searches are slow (1 s to 2 min per departure; all 28 departures about 8.5 minutes once, the 13 first departures of `--preset dev` about 4.5). `--no-best-paths` skips the stage.
- The best path knows the true weather; the policy sails on forecasts. A ratio below 1 can happen because the path aims at checkpoint centres while the evaluation counts the cell.

## Tests

Through `tests/test_evaluation.py` (the test map there is no test map, so the stage writes an empty `bestpaths.json` and the report says so).

## Related

[evaluation](evaluation.md) · [evaluation.reportlib](evaluation.reportlib.md) · [mapgen.testmaps](../mapgen/mapgen.testmaps.md)
