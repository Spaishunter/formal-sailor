---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/maps.py
---

# evaluation.maps

Part of [evaluation](evaluation.md).

## Purpose

Stage 1: turn each map of the config into a local file whose sha256 matches the config.

## Public API

| Name | Meaning |
|---|---|
| `resolve_maps(cfg, out, cache_dir=data/cache/eval_maps, log=print) -> {id: Path}` | resolve every map, write `out/maps/resolved.json` |
| `resolve_map(spec, cache_dir, log)` | one map |
| `load_resolved(out)` | the paths of an earlier run (`--skip-run`) |
| `sha256_file(path)` | streamed sha256 |
| `MapError` | missing file, failed download, checksum mismatch |

## How it works

A local path or `file://` URL is used where it is. An `http(s)://` URL is downloaded once to `cache_dir/<sha256>.nc` (written to `.part`, then renamed); a cached file with the wrong hash is downloaded again. Every file is hashed and compared with the config.

## Gotchas

- A checksum mismatch is a required-stage failure (exit 1), not a skipped map: results from a different map would be silently wrong.
- Maps are normally built locally (`sailor-map build`, `sailor-plan synth-season`); a rebuild with other settings changes the hash, so update the config.

## Tests

`test_map_checksum_and_download` (the download is mocked with `responses`), `test_required_failures_exit_non_zero`.

## Related

[evaluation.config](evaluation.config.md) · [utils.maps](../utils/utils.maps.md)
