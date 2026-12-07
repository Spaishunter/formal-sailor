# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Sailing-drone simulator for a university course (Formal Methods in Robotics & AI), built by a team of three. The code is two packages. **`simulator`** holds the **map builder** (`src/simulator/mapbuilder/`, component 1, done), the **engine** (`src/simulator/engine/`: vessels, damage, base cell, simulation loop, and the batch/GPU copies of the physics), the **map generators** (`src/simulator/mapgen/`: synthetic maps, the behaviour test maps of `eval-maps` one module each, expected best paths), the **viewer** (`src/simulator/viewer/`, `sailor-sim`), the policy **evaluation** (`src/simulator/evaluation/`, `eval-policy`: policy vs baselines over maps × seeds, polars + Quarto/LaTeX PDF) and shared **utils** (`src/simulator/utils/`). **`planners`** holds the **planner** (`src/planners/planner/`, `sailor-plan`: the original course proposal's MDP abstraction, synthesis, runtime monitor and evaluation) and **receding-horizon planner** (`src/planners/rhplan/`, `sailor-rhplan`: the updated proposal `doc/reports/proposal2.tex`, daily forecast-driven window MDPs with a loss bound δ; `base/` is the planner over the reachable states only, `extensions/` the optional coarse states, LP, Pareto sweep, BRUE and benchmarks) and the shared **baselines** (`src/planners/baselines/`: `Policy`, the parent class of every policy, and the baseline policies) and **planner utils** (`src/planners/utils/`: reusable parts such as the forecasts and the geometry over the water cells). A **forecast layer** for wind (`sailor-map forecasts`, archived GFS runs) and a **Copernicus provider** for large maps (`sailor-map build --provider copernicus`) exist too. Optional later: forecasts for waves and currents, and storm cells. Avoid heavyweight frameworks (no ROS or Gazebo).

## Git: only when explicitly asked

Never commit, push or create a new branch unless the user explicitly asks for that action. Leave finished work as uncommitted changes in the working tree. Permission for one action does not cover the others (asked to commit ≠ asked to push or branch) and does not carry over to later changes. If a commit is requested, commit on the current branch.

## Use the code documentation first

`doc/codedoc/` documents the code in plain Markdown (also usable as an Obsidian vault). Read the relevant notes **before** reading or changing source files. They are shorter than the code and record decisions and API facts that the code alone doesn't explain.

- `doc/codedoc/README.md`: entry point listing every note.
- Module notes are named after the import path below the top-level package (`simulator` or `planners`) and live in a folder per subpackage: `src/simulator/mapbuilder/fetch.py` → `doc/codedoc/mapbuilder/mapbuilder.fetch.md`. The component overview is `doc/codedoc/<subpackage>/<subpackage>.md`. Each has Purpose, Public API, How it works, Gotchas, Tests and Related sections.
- Topic notes:
  - `guides/architecture.md`: layout and design decisions.
  - `guides/roadmap.md`: planned components and their hooks.
  - `guides/user-guide.md`: first-time user walkthrough.
  - `reference/conventions.md`: array order, direction conventions, units, UTC.
  - `reference/dataset-format.md`: the map file, which is the contract between components.
  - `reference/open-meteo.md`: API facts verified against the live service.
  - `reference/testing.md`: the fake API and fixtures.
- Follow the relative Markdown links between notes (`[x](../planner/planner.md#heading)`).

**Keep the docs in sync, in the same change as the code (this is not a request to commit):**
- Changed a public function, parameter, default or behaviour? Update its module note.
- Changed the dataset layout? Update `reference/dataset-format.md` and bump `FORMAT_VERSION` in `build.py`.
- New module? Add `doc/codedoc/<subpackage>/<subpackage>.<module>.md` with the same sections and `source:` frontmatter, and link it from `README.md` (the index) and the component note (e.g. `mapbuilder/mapbuilder.md`).
- Link with relative Markdown links (`[mapbuilder.grid](../mapbuilder/mapbuilder.grid.md)`, headings as GitHub slugs `#forecast-layer`), not `[[wiki links]]`, and make sure the target file and heading exist.
- The root `README.md` is the general repo guide. Keep module-level detail in `doc/codedoc/`, not in the README.

## Commands

```bash
uv pip install --python .venv -e ".[dev]"   # or pip install -e ".[dev]" inside .venv (Python >= 3.11)
.venv/bin/pytest                            # the fast tests (default skips -m slow); the network is always mocked
.venv/bin/pytest -m slow                    # the slow ones (best-path searches, Quarto, benchmarks; ~6 min); -m "" runs all
.venv/bin/pytest tests/test_build.py::test_second_build_makes_zero_network_calls   # one test
sailor-map build --start 2025-03-01 --end 2025-03-14 --lat 26.5 --lon -91.0 --cell-km 5 --size 30 [--dry-run]
sailor-map build ... --provider copernicus   # bulk ERA5 + Copernicus Marine; needs ".[copernicus]" and credentials
sailor-map build ... --size 150 --size-y 50   # a rectangular map (150 wide x 50 high)
sailor-map forecasts data/maps/<map>.nc --provider ecmwf   # real ECMWF wind/gust/wave forecasts (ECMWF Open Data, no quota); needs ".[ecmwf]"
sailor-map preview data/maps/<map>.nc --index 0
sailor-map animate data/maps/<map>.nc --every 3
sailor-sim view data/maps/<map>.nc [--vessel saildrone-rudder]   # interactive; --synthetic needs no map
sailor-sim view --synthetic --steps 120 --snapshot out.png        # headless check of the viewer
sailor-sim view data/maps/synthetic_season.nc --policy data/results/synthetic --start 2025-10-03   # policy sails a mission
sailor-plan synth-season data/maps/synthetic_season.nc             # planner demo map, no network
sailor-plan run data/maps/synthetic_season.nc --scenario data/scenarios/synthetic.json --out data/results/synthetic --workers 6
sailor-rhplan run data/maps/synthetic_season.nc --scenario data/scenarios/rh_synthetic.json --out data/results/rh_synthetic --workers 6   # updated proposal (proposal2.tex)
sailor-sim view data/maps/synthetic_season.nc --policy data/results/rh_synthetic --start 2025-10-21   # watch the receding-horizon planner
eval-policy --policy data/results/coarse_test/fine --config data/scenarios/eval_maps.yaml --baselines waypoint,isochrone --workers 6   # policy vs baselines over maps x seeds, PDF report (needs ".[eval]" + quarto)
eval-policy --config data/scenarios/eval_maps.yaml --policy P --compare NAME=FOLDER --settings "NAME={window_days: 5}" --baselines all [--preset dev|full]   # the YAML holds only maps/seeds/metrics; agents come from flags; dev (default) = 1 run per agent and map, full = 10; earlier evaluations' policies are absorbed automatically (--no-history)
POLICY=data/results/coarse_test/coarse050 scripts/eval_policies.sh review [dev|full]   # review one policy: behaviour, compute, comparison with everything tested before
scripts/eval_policies.sh [dev|full]   # every receding-horizon configuration as flags; then: bash data/results/eval/eval_maps-dev/watch.sh MAP_ID RUN (re-sail a run in the viewer)
eval-maps && eval-policy --policy data/results/rh_synthetic --config data/scenarios/eval_testmaps.yaml --baselines all --workers 6   # twelve test maps (eight behaviour maps, four known-optimal benchmarks), a development benchmark (eval-maps --play NAME|all shows the expected best paths)
uv pip install --python .venv -e ".[gpu]"   # optional: PyTorch, GPU rollouts (CUDA / Apple MPS); Intel Arc/XPU: pip install torch --index-url https://download.pytorch.org/whl/xpu
```

`data/` is gitignored except `data/scenarios/` (the tracked mission scenarios). It holds the built maps (`data/maps/`), the permanent HTTP cache (`data/cache/open_meteo.sqlite`) and the planner results (`data/results/`, local only). A real build makes real API calls against rate-limited free quotas. Use `--dry-run` first, and prefer small maps when you only need to verify something.

## Rules that are easy to break

These are summarised from the docs. The details and the reasons are in the linked notes.

- Arrays are `[time, y, x]`, with row 0 the south and column 0 the west. Wind, waves and swell directions say where they come **from**; currents say where they flow **to**. Never interpolate raw angles. → `conventions.md`
- Open-Meteo behaviour was probed on the live API. Don't "fix" it from memory. → `open-meteo.md`
  - Use `cell_selection=nearest` for every source.
  - The marine API returns 200 with all-null data for out-of-coverage dates, so coverage is checked locally.
  - `wind_speed_unit=ms` also sets the unit of currents.
- Never fill data silently. Fills go through `fill_nearest` and are recorded in `*_filled` and `fill_report`. → `mapbuilder.interp.md`
- New data sources are entries in `SOURCES` (`sources.py`). The pipeline loops over them. → `mapbuilder.sources.md`
- Tests must not hit the network. Use the `fake_api` and `build_kwargs` fixtures, and pass `today=TODAY`. → `testing.md`
- Open-Meteo data is CC BY 4.0, and the attribution must stay in datasets and figures. Copernicus maps (`--provider copernicus`) carry the C3S/Copernicus Marine credit instead, ECMWF forecast archives (`--provider ecmwf`) the ECMWF credit (CC BY 4.0); keep them too.
- Large maps go through `--provider copernicus` (ERA5 + Copernicus Marine box downloads, no per-point quota). Its dataset IDs and variable names were checked against the live catalogues; don't change them from memory. → `mapbuilder.copernicus.md`
- `simulator` never imports `planners` (`tests/test_layout.py`). Shared helpers go in `simulator/utils/`; physics shared by the planners goes in `simulator/engine/`. Planners reach the viewer only through the `sailor_sim.policies` entry points (a `view.py` per planner); reinstall after changing entry points. → `guides/architecture.md`, `viewer/viewer.policies.md`
- A vessel's only output is `VesselOutput(heading, speed through water)`; the engine adds the current. New vessels = control mixin + class attributes, registered in `VESSELS`. → `engine.md`
- `BatchSim` (`simulator/engine/batch.py`) copies the engine physics, and `TorchBatchSim` (GPU) copies it again. Change one, change all (`test_batch_matches_simulation` and `test_torch_batch_matches_numpy` must keep passing). → `engine/engine.batch.md`, `engine/engine.batch_torch.md`
- Use the helpers in `src/simulator/utils/` (angles, process pools, statistics, JSON, figure background, maps, time, navigation) instead of writing another copy; angle maths goes through `utils.angles`. → `utils/utils.md`
- `--workers N` works on Windows too: `utils.parallel` uses spawn where there is no fork, and the shared setup is pickled once per worker. → `utils/utils.parallel.md`
