---
tags: [codedoc, planner]
source: src/planners/planner/view.py
---

# planner.view

Part of [planner](planner.md).

## Purpose

Makes `sailor-plan run` output folders viewable: `sailor-sim view MAP --policy FOLDER` sails the synthesised policy. It is the `planner` entry of the `sailor_sim.policies` group ([viewer.policies](../viewer/viewer.policies.md)).

## Public API

`SOURCE = PlannerPolicies()`, a `PolicySource`:

| Member | Value |
|---|---|
| `name` | `"sailor-plan"` |
| `comparisons` | none (`--baselines` is not offered) |
| `matches(folder)` | the folder has `plan.npz` and `summary.json` |
| `scenario(folder)`, `fingerprint(folder)` | for `eval-policy` ([viewer.policies](../viewer/viewer.policies.md)): the `scenario` of `summary.json` and the sha256 of that file; None without it |
| `runner_factory(folder, env, opts)` | loads the policy ([planner.execute › load_policy](planner.execute.md#load_policy)), checks that its weather labels cover the map's hours, and returns a factory of `MissionRunner`s (with the weather state names, for the viewer's panel) |

## How it works

The scenario comes from `opts.scenario` or from `summary.json`. The departure is `opts.start`, or the start of the scenario's test period.

## Tests

`tests/test_layout.py::test_find_source_by_folder`; `tests/test_planner.py` runs `sailor-sim view --policy` on a synthesised folder.

## Related

[viewer.cli](../viewer/viewer.cli.md), [planner.execute](planner.execute.md), [rhplan.view](../rhplan/rhplan.view.md).
