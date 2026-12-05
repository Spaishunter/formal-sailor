---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/history.py
---

# evaluation.history

Part of [evaluation](evaluation.md).

## Purpose

The earlier policies of a review. Every policy that another evaluation sailed (its `--policy` and its `--compare` configurations) is absorbed into this one as a frozen agent, so the report compares the reviewed policy with every configuration tested before without sailing them again. There is no flag to ask for it: it happens on every run unless `--no-history` is given.

## Public API

| Name | Meaning |
|---|---|
| `History(cfg, folder, current, commit, root=None, log=print)` | the stage for the agents `current` that sail now, with this run's `commit` (`run.json` `git`: `commit`, `dirty`); `root` = where to look (default: the parent of the output folder, i.e. `data/results/eval`) |
| `History.candidates() -> (entries, skipped)` | one entry per own policy of every evaluation under `root` (`run.json`, `maps/resolved.json` and `agents.json` or `config.resolved.yaml` present), and the folders left out |
| `History.absorb() -> [Agent]` | copy the matching episodes into the output folder; returns the earlier agents and writes `out/history.json` |
| `SKIP_DIRS` | `_baselines`, `_drafts`, `_bestpaths`: never evaluations |

An earlier agent is an `Agent` with `origin = {eval, name, commit, dirty, date}` ([evaluation.agents](evaluation.agents.md)): `group == "earlier"`, and its name is its label, `<name>@<commit7>` (`+` for uncommitted changes); the evaluated policy of an earlier run is named after its folder (`fine@1a2b3c4`).

## How it works

1. Every sibling folder of the output folder (except `SKIP_DIRS` and itself) that holds an evaluation is read, also one that stopped early (its episodes are complete ones). Its own policies are candidates: from `agents.json`, or, for an evaluation from before it, the policy of `run.json` and the entries of `config.resolved.yaml` `baselines` with a `policy` folder and no `controller` (`eval_all_configs` and the other evaluations of early December 2026); baselines are not (they sail in this run, mostly from the baseline cache), and neither are agents that were themselves absorbed (they are found in their own folder).
2. One entry per configuration and code: the key is (policy folder + settings, commit, dirty). Of several runs with the same key the newest (`run.json` `date_utc`) wins. A key equal to that of a policy sailed now (same folder, settings and commit) is skipped: the fresh run already shows it.
3. For each entry, the episodes on the maps of this config whose sha256 matches, and only the (start, seed) pairs this preset sails, are copied: the trajectory, its planned states, plan records and value maps, renamed to the new agent, with `imported_from` in the meta row. An entry without any matching episode is skipped.
4. `history.json`: `root`, `absorbed` (agent, origin, episodes, maps) and `skipped` (folder, agent, reason). The report's appendix prints both ([evaluation.reportlib](evaluation.reportlib.md) `history_table`).

`cli.Evaluation` runs the stage after the rollouts (and on `--skip-run`, so a re-render also picks up newer evaluations) and saves `agents.json` as: the policies sailed now, the earlier ones, then the baselines.

## Gotchas

- The episodes keep what their own code gave: an earlier policy is not re-sailed with today's code. Its commit is in its label, its settings in the report's configuration table.
- Before absorbing, `absorb` deletes every agent folder in `rollouts/` that is not an agent sailed now: the imports of an earlier run of the same evaluation. Otherwise a map changed since (another sha256) would keep its old episodes under an earlier policy, as happened after the maze, storm_maze and reef_current maps grew.
- An earlier policy may lack maps (the benchmark maps came after the first evaluations) or runs (another preset): its means cover the episodes it has, and `EvalFolder.episodes` does not require them ([evaluation.folder](evaluation.folder.md)). Paired differences only use runs both have.
- Episodes sailed before the plan records existed (`ROLLOUT_VERSION` < 5) have no `plan` meta, so their compute and prediction columns show –; before version 4 the trajectories had no `twa_deg`, so their no-go time is –.
- An earlier policy's overall means cover only the maps it sailed (the older ones lack the four benchmarks): compare them through the paired differences and the per-map tables, not the overall means alone.
- Deleting or renaming an old evaluation folder removes it from later reviews.

## Tests

`tests/test_evaluation.py::test_history_absorbs_earlier_policies`: a different configuration is absorbed with its commit and its episodes, baselines never; the same configuration and code as a policy sailed now is skipped; a changed map (sha256) shares no episode; `--no-history` leaves them out; an evaluation from before `agents.json` is read from its `run.json` and config.

## Related

[evaluation](evaluation.md) · [evaluation.agents](evaluation.agents.md) · [evaluation.cli](evaluation.cli.md)
