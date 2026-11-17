---
tags: [codedoc, viewer]
source: src/simulator/viewer/cli.py
---

# viewer.cli

Part of [[engine]].

## Purpose

The `sailor-sim` command (entry point `simulator.viewer.cli:main`, declared in `pyproject.toml`).

## Public API

```bash
sailor-sim view data/maps/<map>.nc [--vessel saildrone|saildrone-rudder] [--x KM --y KM]
                [--heading DEG] [--start ISO] [--dt S] [--seed N]
                [--field wind|waves|current|none] [--show OVERLAY]... [--hide OVERLAY]...
                [--snapshot out.png --steps N]
sailor-sim view --synthetic            # no map file needed
sailor-sim run  <map>.nc|--synthetic [--heading DEG] [--hours H] ...
```

| Option | Meaning |
|---|---|
| `--synthetic` | use [[engine.environment#synthetic_map]] instead of a file |
| `--vessel` | a key of `VESSELS` ([[engine]]) |
| `--x`, `--y` | start in km east / north of the map centre (default 0, 0) |
| `--heading` | initial heading, also the initial target for heading control |
| `--start` | start time (UTC ISO), default the first time step |
| `--dt` | time step in seconds (default 60) |
| `--seed` | damage random seed |
| `view --field` | initial background field |
| `view --show NAME`, `--hide NAME` | switch an overlay on/off at start, repeatable; names as in [[viewer.app#Layout]], e.g. `--show "damage risk" --hide track`. Unknown names return 2 |
| `view --snapshot PATH --steps N` | run N steps headless and save a PNG instead of opening a window |
| `run --hours H` | headless run holding the initial controls; prints events and the final state |

Returns 2 with an error message if the start is on land, off the map, or outside the time range.

## Tests

`tests/test_viewer.py::test_cli_snapshot_and_run`. See [[testing]].

## Related

[[viewer.app]] · [[mapbuilder.cli]]
