---
tags: [codedoc, utils]
source: src/simulator/utils/jsonio.py
---

# utils.jsonio

Part of [utils](utils.md).

## Purpose

Write results that contain numpy values as JSON (`summary.json` of both planners).

## Public API

`to_json(o)`, the `default=` of `json.dump(s)`:

| Input | Output |
|---|---|
| numpy integer, float, bool | Python `int`, `float`, `bool` |
| numpy array | list |
| anything else (e.g. `datetime64`) | `str(o)` |

## Gotchas

- `datetime64` deliberately goes through `str` (ISO text). `.item()` would turn nanosecond times into integers.
- Before the move, the original planner's version wrote numpy bools as the strings `"True"`/`"False"`; they are now JSON `true`/`false`. Nothing reads these fields back.

## Tests

`tests/test_utils.py::test_to_json_handles_numpy`. See [testing](../reference/testing.md).

## Related

[planner.pipeline](../planner/planner.pipeline.md) · [rhplan.pipeline](../rhplan/rhplan.pipeline.md)
