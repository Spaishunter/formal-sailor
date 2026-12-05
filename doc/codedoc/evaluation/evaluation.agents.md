---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/agents.py
---

# evaluation.agents

Part of [evaluation](evaluation.md).

## Purpose

Who sails in an evaluation. The config file never says ([evaluation.config](evaluation.config.md)); the `eval-policy` flags do, and the list is saved as `out/agents.json` for the later stages, the report and the viewer.

## Public API

| Name | Meaning |
|---|---|
| `Agent(name, folder, controller=None, settings=None)` | frozen dataclass: a policy folder (the evaluated one, named `policy`, or a `--compare` configuration) or a comparison controller of the policy's planner; `settings` are planner settings laid over each map's scenario |
| `Agent.from_flags(policy, src, compare=(), settings=(), baselines="") -> [Agent]` | the policy, the `--compare NAME=FOLDER` folders in flag order (with `--settings NAME=MAPPING`, a YAML mapping; `policy=` for the evaluated policy), then the `--baselines` controllers (`all` = every `comparisons` of the source `src`); `ConfigError` for a malformed flag, a repeated or reserved name, a missing folder, an empty or non-mapping setting, an unknown controller |
| `origin` | None for an agent that sails in this run; for an earlier policy absorbed from another evaluation ([evaluation.history](evaluation.history.md)) `{eval, name, commit, dirty, date}` |
| `is_policy`, `is_own`, `is_earlier`, `group`, `label` | the evaluated policy; a policy of ours (a folder) rather than a baseline; an earlier policy; `policy` / `earlier` / `baseline`, the order of every table of the report; the name the report shows (the folder name for the evaluated policy, which the report sets in bold; `name (controller)` when they differ, `<name>@<commit>` for an earlier policy) |
| `to_json()`, `Agent.from_json(d)` | the rows of `agents.json` (`EvalFolder.save_agents`, `EvalFolder.agents`, [evaluation.folder](evaluation.folder.md)) |
| `scenario(spec, folder) -> Path or None` | the scenario the agent sails on a map: the map's `scenario`, or with `settings` that scenario (else the policy folder's own, from `summary.json`) with the settings laid over it, written to `out/scenarios/<agent>__<map>.json`; None = the folder's own scenario |
| `key(spec, scenario, code, forecast_per_seed)` | everything the agent's rollouts on a map depend on: folder, controller, the policy's `summary.json` hash, map sha256, seeds, starts, runs, time limit, scenario hash, package version, code hash, `ROLLOUT_VERSION` ([evaluation.rollouts](evaluation.rollouts.md)) |
| `POLICY = "policy"`, `package_version()` | the reserved name of the evaluated policy; the installed version of `formal-sailor` |

```bash
eval-policy --policy data/results/coarse_test/fine --config data/scenarios/eval_maps.yaml \
    --settings "policy={late_step_hours: [6, 12]}" \
    --compare rh-w5=data/results/rh_melissa_long --settings "rh-w5={window_days: 5, n_headings: 16}" \
    --baselines waypoint,isochrone
```

## How it works

Settings configure policy folders only; a controller has none. Several configurations of one planner sail the same missions on the same maps, starts and seeds; the maps keep their `scenario`, so the comparison controllers keep their cache key and are not sailed again. `eval-policy --skip-run` without agent flags reads `agents.json` back, so a re-render keeps the agents that sailed.

## Gotchas

- Folders are stored resolved (absolute), so `agents.json` reads back from any working directory.
- Agents compare equal with their settings; `hash` leaves the settings out (a dict cannot be hashed).

## Tests

`tests/test_evaluation.py::test_agent_flags_choose_policies_settings_and_baselines` (flags, errors, the `agents.json` round trip, settings laid over the map's scenario), `test_settings_configure_a_policy_baseline_on_the_map_scenario`.

## Related

[evaluation.cli](evaluation.cli.md) · [evaluation.rollouts](evaluation.rollouts.md) · [viewer.policies](../viewer/viewer.policies.md)
