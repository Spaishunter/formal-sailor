---
tags: [codedoc, utils]
source: src/simulator/utils/jsonio.py
---

# utils.jsonio

Part of [utils](utils.md).

## Purpose

JSON files: reading and writing them (UTF-8 always, so Windows' codepage never applies), results that contain numpy values (`summary.json` of both planners), and stable hashes of JSON values for cache keys.

## Public API

| Function | Does |
|---|---|
| `read_json(path)` | the JSON value in a UTF-8 file |
| `write_json(path, obj, indent=2, sort_keys=False, default=None, end="")` | `obj` as UTF-8 JSON (the `json.dumps` options; `default=to_json` for numpy values), followed by `end` |
| `read_jsonl(path)`, `write_jsonl(path, rows, sort_keys=True)` | the objects of a JSON-lines file (one per non-empty line); write them one per line (the evaluation's `episodes.jsonl`, [evaluation.folder](../evaluation/evaluation.folder.md)) |
| `stable_hash(obj, n=None, algo="sha256", default=None)` | hex digest of `obj` as JSON with sorted keys, cut to `n` characters |
| `to_json(o)` | the `default=` of `json.dump(s)`, below |

`to_json`:

| Input | Output |
|---|---|
| numpy integer, float, bool | Python `int`, `float`, `bool` |
| numpy array | list |
| anything else (e.g. `datetime64`) | `str(o)` |

## Gotchas

- `datetime64` deliberately goes through `str` (ISO text). `.item()` would turn nanosecond times into integers.
- `stable_hash` keys caches on disk: the window-model store ([rhplan.base.planner](../rhplan/rhplan.base.planner.md), `sha1`, 10), the episode cache ([evaluation.rollouts](../evaluation/evaluation.rollouts.md), 20), the config hash ([evaluation.config](../evaluation/evaluation.config.md)) and the Copernicus downloads ([mapbuilder.copernicus](../mapbuilder/mapbuilder.copernicus.md), `sha1`, 12). Changing the algorithm, the length or the JSON options invalidates those caches.
- Before the move, the original planner's version wrote numpy bools as the strings `"True"`/`"False"`; they are now JSON `true`/`false`. Nothing reads these fields back.

## Tests

`tests/test_utils.py::test_to_json_handles_numpy`. See [testing](../reference/testing.md).

## Related

[planner.pipeline](../planner/planner.pipeline.md) · [rhplan.pipeline](../rhplan/rhplan.pipeline.md) · [evaluation.folder](../evaluation/evaluation.folder.md)
