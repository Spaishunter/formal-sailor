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
                [--field wind|waves|current|risk|none] [--show OVERLAY]... [--hide OVERLAY]...
                [--snapshot out.png --steps N]
sailor-sim view --synthetic            # no map file needed
sailor-sim view <map>.nc --policy results/<run> [--scenario S.json] [--start ISO]   # the policy sails
sailor-sim view <map>.nc --policy results/A --policy results/B ...                  # several policies, one window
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
| `view --policy DIR` | a `sailor-plan run` output folder: the synthesised policy sails a mission from the base ([[viewer.app#Policy mode]], [[planner.execute#load_policy]]). The map must be the one the policy was synthesised on (checked by the number of hours). Starts at 20 steps per frame. A `sailor-rhplan run` folder (its `summary.json` scenario has `window_days`) is detected: the receding-horizon planner ([[rhplan.runner]]) replans live every day from the folder's cached window MDPs (missing ones are built, on the GPU if present) and departs at `--start` or the first test mission start |
| `view --policy A --policy B …` | several policies sail the same mission in one window, one boat each ([[viewer.multi]]); `sailor-plan` and `sailor-rhplan` folders can be mixed on the same map |
| `view --policy RH --baselines` | with a `sailor-rhplan run` folder: the comparison policies of `BASELINES`: waypoint follower, gust-limit rule, naive tacking sailor ([[rhplan.runner#Baselines]]), isochrone weather routing and Jaulin & Le Bars line following ([[rhplan.routing]]) sail the same mission beside the planner(s) |
| `view --scenario S.json` | with `--policy`: override the scenario stored in `summary.json` |
| `view --start ISO` | with `--policy`: departure time, default the start of the scenario's test period; `--x/--y/--heading/--vessel/--dt` do not apply, the scenario sets them |
| `run --hours H` | headless run holding the initial controls; prints events and the final state |

Returns 2 with an error message if the start is on land, off the map, or outside the time range.

## Tests

`tests/test_viewer.py::test_cli_snapshot_and_run`. See [[testing]].

## Related

[[viewer.app]] · [[mapbuilder.cli]]
