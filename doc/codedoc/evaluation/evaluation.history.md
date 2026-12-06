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
| `History.candidates() -> (candidates, skipped)` | one `Candidate` (agent, evaluation folder, date, commit, dirty, map sha256s; `key`) per own policy of every evaluation under `root` (`run.json`, `maps/resolved.json` and `agents.json` present), and the folders left out |
| `History.forget()` | remove what an earlier run of this evaluation absorbed: every agent folder in `rollouts/` not sailed now, and `history.json` |
| `History.absorb() -> [Agent]` | copy the matching episodes into the output folder; returns the earlier agents (newest run first) and writes `out/history.json` |
| `SKIP_DIRS` | `_baselines`, `_drafts`, `_bestpaths`: never evaluations |

An earlier agent is an `Agent` with an `Origin(eval, name, commit, dirty, date)` ([evaluation.agents](evaluation.agents.md)): `group == "earlier"`, and its name is its label, `<name>@<commit7>` (`+` for uncommitted changes); the evaluated policy of an earlier run is named after its folder (`fine@1a2b3c4`).

## How it works

1. Every sibling folder of the output folder (except `SKIP_DIRS` and itself) that holds an evaluation is read, also one that stopped early (its episodes are complete ones). Its own policies are candidates, from its `agents.json` (`EvalFolder.sailed_agents`); baselines are not (they sail in this run, mostly from the baseline cache), and neither are the policies it absorbed itself (they are found in their own folder). The evaluations from before `agents.json` (`eval_all_configs` and the others of early December 2026) were given one once, from their `run.json` and `config.resolved.yaml`.
2. One entry per configuration and code: the key is (policy folder + settings, commit, dirty). The candidates are taken newest first (`run.json` `date_utc`); of several with the same key the first, the newest, wins. A key equal to that of a policy sailed now (same folder, settings and commit) is skipped: the fresh run already shows it.
3. For each entry, the episodes on the maps of this config whose sha256 matches, and only the (start, seed) pairs this preset sails, are copied with `EpisodeStore.copy` ([evaluation.episodes](evaluation.episodes.md)), the routine the baseline cache uses: the trajectory, its planned states, plan records and value maps, renamed to the new agent, with `imported_from` in the meta row. An entry without any matching episode is skipped.
4. `history.json`: `root`, `absorbed` (agent, folder, settings, the origin's fields, episodes, maps) and `skipped` (folder, agent, reason). `EvalFolder.agents` reads the earlier agents from `absorbed` (`Agent.from_history`); `agents.json` holds only the agents sailed here. The report's appendix prints both ([evaluation.reportlib](evaluation.reportlib.md) `history_table`).

`cli.Evaluation` calls `forget` and then runs the stage after the rollouts (also on `--skip-run`, so a re-render picks up newer evaluations; with `--no-history` only `forget`).

## Gotchas

- The episodes keep what their own code gave: an earlier policy is not re-sailed with today's code. Its commit is in its label, its settings in the report's configuration table.
- Before absorbing, `forget` deletes every agent folder in `rollouts/` that is not an agent sailed now: the imports of an earlier run of the same evaluation. Otherwise a map changed since (another sha256) would keep its old episodes under an earlier policy, as happened after the maze, storm_maze and reef_current maps grew.
- An earlier policy may lack maps (the benchmark maps came after the first evaluations) or runs (another preset): its means cover the episodes it has, and `EvalFolder.episodes` does not require them ([evaluation.folder](evaluation.folder.md)). Paired differences only use runs both have.
- Episodes sailed before the plan records existed (`ROLLOUT_VERSION` < 5) have no `plan` meta, so their compute and prediction columns show –; before version 4 the trajectories had no `twa_deg`, so their no-go time is –.
- An earlier policy's overall means cover only the maps it sailed (the older ones lack the four benchmarks): compare them through the paired differences and the per-map tables, not the overall means alone.
- Deleting or renaming an old evaluation folder removes it from later reviews.

## Tests

`tests/test_evaluation.py::test_history_absorbs_earlier_policies`: a different configuration is absorbed with its commit and its episodes, baselines never; the same configuration and code as a policy sailed now is skipped; a changed map (sha256) shares no episode; a configuration sailed at another commit is absorbed under that commit; `--no-history` leaves them out, also on a re-render of an evaluation that had absorbed some.

## Related

[evaluation](evaluation.md) · [evaluation.agents](evaluation.agents.md) · [evaluation.cli](evaluation.cli.md)
