---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib/base.py
---

# evaluation.reportlib.base

Part of [evaluation.reportlib](evaluation.reportlib.md).

## Purpose

The data side of the report: the output folder read once, the agents and their groups, episodes, tracks, plan records, means per agent (and map), and the orderings every table and figure shares. `ReportBase` is the parent of `Report`.

## Public API

`ReportBase(out)` reads the output folder through an [EvalFolder](evaluation.folder.md) (`folder`): `run.json` (`run`), the resolved config as an `EvalConfig` (`cfg`), the agents (`by_name`), the map paths (`maps`), `metrics/*.parquet` (`summary`, `per_map`, `episodes`, `ep_metrics`, `paired`), `history.json` and `bestpaths.json`.

`current` = the policies sailed now (`policy` first, then the `--compare` ones), `earlier` = those absorbed from other evaluations ([evaluation.history](evaluation.history.md)), `own` = both, `baselines` = the comparison controllers; `agents` lists them in that order, and `colors` / `styles` give each a colour (`PALETTE`, Okabe–Ito, policy first) and a line style.

| Method | Returns |
|---|---|
| `label(agent)`, `tlabel(agent)` | `Agent.label` ([evaluation.agents](evaluation.agents.md)); the LaTeX name for tables, `\textbf` for the evaluated policy |
| `_bold(fig)` | the figure, with the policy's name in bold in tick labels, legends and annotations; every figure method returns through it |
| `env(map_id)` | the map's `Environment` (`Environment.from_file`, kept per map) |
| `episode(agent, map_id, start, seed)`, `trajectory(...)`, `windows(...)`, `value_maps(...)` | one meta row; its track; its plan records (one row per replan); its value maps at the series' moments (`moment, hours, iy, ix, value`); None where missing (value maps also for rollouts from before `moment`) |
| `reference_mission(map_id)` | (start, seed) of the map's first run (`MapSpec.episodes()[0]`, the run `--preset dev` sails) |
| `top_episodes(map_id, k=5)`, `mission_top(map_id, k=5)` | the policy's best episodes; the policy's episode on the reference mission and the `k` best other agents there (both by `episode_key`) |
| `best_others(k=5)` | the `k` best agents besides the policy over all maps (by `result_key`) |
| `means(names, by_map=False)` | {agent (or (agent, map)): {metric: mean, n}} from `episode_metrics`, NaN left out |
| `commit(agent)` | the short commit an agent sailed with (`+`: uncommitted changes) |
| `worst(k, by)`, `crashes()` | the worst policy episodes by a metric (failures first); the crashed ones |
| `decimals` | decimals per metric for the whole report: 2 for rates and values up to 1, else 1 |
| `agent_table()` | polars `name, label, group, commit, color` |

Module functions: `loads(v)` (a JSON column of an episode row, parsed if it is a string: `episodes.decode`, [evaluation.episodes](evaluation.episodes.md)), `result_key(means)` (highest success rate, then shortest mean time; NaN last), `episode_key(row)` (successes, then most checkpoints, then shortest time). `RANKS`: the blues of the top-5 paths, best darkest.

## How it works

The metric tables are read once in `__init__`; environments are opened on first use and kept. The orderings are module functions so the tables (`_best`, rank table), the charts (`best_others`) and the map views (`top_episodes`, `mission_top`) rank the same way.

## Gotchas

- An episode row stores `checkpoints`, `base`, `events` and `plan` as JSON text in parquet but as lists or dicts in memory: read them through `loads`.
- `_delta_of(agent)` reads δ from `Agent.sailed_scenario` ([evaluation.agents](evaluation.agents.md)), the scenario the agent sailed.
- `plan_shape(agent, map_id)` is the window MDP the agent's plans recorded on a map (`step_hours`, `window_h`, `window_steps`, `n_headings`, `samples_side`, `est_dt_s`, `cells`; {} without plan records), `devices(agent)` where they were built; the compute section reads them instead of a planner's scenario defaults.
- `source(agent)` is the planner that loads an agent's folder (`viewer.policies.find_source` over the installed sources), None if none does; the configuration table asks it what the settings mean.

## Tests

Through `test_route_plot_views_and_weather_series` and `test_review_tables_and_figures` (`tests/test_evaluation.py`).

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.folder](evaluation.folder.md) · [evaluation.stats](evaluation.stats.md)
