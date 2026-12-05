---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib/settings.py
---

# evaluation.reportlib.settings

Part of [evaluation.reportlib](evaluation.reportlib.md).

## Purpose

What the policies' scenario settings mean, for the configuration table.

## Public API

| Name | Returns |
|---|---|
| `SETTING_NOTES` | per scenario setting ([rhplan.base.config](../rhplan/rhplan.base.config.md)) one line on what it does, printed under the configuration table |
| `describe_settings(settings)` | a policy's settings in a few words, e.g. "5-day window, 16 headings, coarse states (growth 0.5), direct navigation"; "the map scenarios as they are" without any |

## How it works

Known keys get words, the rest are listed as `key = value`.

## Gotchas

- A new scenario setting needs a line in `SETTING_NOTES`, else the table lists it without an explanation.

## Tests

`test_review_tables_and_figures` (`tests/test_evaluation.py`).

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.reportlib.tables](evaluation.reportlib.tables.md)
