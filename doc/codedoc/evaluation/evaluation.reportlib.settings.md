---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib/settings.py
---

# evaluation.reportlib.settings

Part of [evaluation.reportlib](evaluation.reportlib.md).

## Purpose

What the policies' scenario settings mean, for the configuration table. The planner that loads a policy folder knows; this package does not (it never imports `planners`).

## Public API

| Name | Returns |
|---|---|
| `describe_settings(settings, source=None)` | a policy's settings in a few words: the source's `describe_settings` (the `PolicySource` default without a source: `key = value, ...`) (for `sailor-rhplan` folders e.g. "5-day window, 16 headings, coarse states (growth 0.5), direct navigation", [rhplan.view](../rhplan/rhplan.view.md)), else `key = value, ...`; "the map scenarios as they are" without any |
| `setting_note(key, source=None)` | one line on what the setting does (the source's `setting_notes`), "" if it does not say |

## How it works

`source` is the policy source of the folder ([viewer.policies](../viewer/viewer.policies.md), `ReportBase.source`); both hooks are optional on a source.

## Gotchas

- A new scenario setting of the receding-horizon planner needs a line in `planners.rhplan.view.SETTING_NOTES`, else the table lists it without an explanation.
- A folder that no installed source recognises any more (deleted, moved) gets the plain `key = value` description.

## Tests

`test_review_tables_and_figures` (`tests/test_evaluation.py`), `test_view_describes_the_scenario_settings` (`tests/test_rhplan.py`).

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.reportlib.tables](evaluation.reportlib.tables.md) · [rhplan.view](../rhplan/rhplan.view.md)
