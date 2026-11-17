"""``sailor-plan``: run the proposal's pipeline on a map.

    sailor-plan synth-season data/maps/season.nc --size 20 --days 183
    sailor-plan run data/maps/season.nc --scenario scenarios/synthetic.json --out results/demo
    sailor-plan run data/maps/<real map>.nc --scenario scenarios/florida.json --out results/florida
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import xarray as xr


def _load(path: str) -> xr.Dataset:
    ds = xr.load_dataset(path)
    if "land_mask" in ds:
        ds["land_mask"] = ds["land_mask"].astype(bool)
    return ds


def concat_maps(maps: list[xr.Dataset]) -> xr.Dataset:
    """Join maps along time. The grids must be identical and the times must
    follow each other at the same step; overlapping hours are taken once."""
    first = maps[0]
    for m in maps[1:]:
        for k in ("x", "y"):
            if not np.array_equal(m[k].values, first[k].values):
                raise ValueError("maps have different grids")
        if not np.array_equal(m.land_mask.values, first.land_mask.values):
            raise ValueError("maps have different land masks")
    static = [v for v in first.data_vars if "time" not in first[v].dims]
    timed = [m.drop_vars(static) for m in maps]
    ds = xr.concat(timed, dim="time", data_vars="minimal", coords="minimal", compat="override",
                   join="override")
    _, keep = np.unique(ds.time.values, return_index=True)
    ds = ds.isel(time=np.sort(keep))
    step = np.diff(ds.time.values)
    if step.size and (step != step[0]).any():
        raise ValueError("the maps leave gaps in time")
    for v in static:
        ds[v] = first[v]
    ds.attrs = dict(first.attrs, title=f"{first.attrs.get('title', 'map')} (joined {len(maps)} maps)")
    return ds


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sailor-plan", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("synth-season", help="write a synthetic multi-month map (no network)")
    s.add_argument("out")
    s.add_argument("--size", type=int, default=20)
    s.add_argument("--cell-km", type=float, default=5.0)
    s.add_argument("--days", type=int, default=183)
    s.add_argument("--seed", type=int, default=3)
    s.add_argument("--start", default="2025-06-01")

    c = sub.add_parser("concat", help="join maps of the same grid along time (e.g. monthly builds)")
    c.add_argument("out")
    c.add_argument("maps", nargs="+")

    r = sub.add_parser("run", help="estimate the MDP, synthesise, evaluate, write a report")
    r.add_argument("map", help="map dataset (.nc) from sailor-map build or synth-season")
    r.add_argument("--scenario", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--samples", type=int, default=100, help="runs per (level, action, damage, cell)")
    r.add_argument("--as-samples", type=int, default=None,
                   help="runs for the lambda_0 = 0 model (default samples / 2)")
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--missions-b", type=int, default=60, help="missions on chain-sampled weather")
    r.add_argument("--every-h", type=int, default=24, help="spacing of held-out start times")
    r.add_argument("--workers", type=int, default=1)
    r.add_argument("--no-reuse", action="store_true", help="re-estimate even if model.npz matches")
    r.add_argument("--skip-eval", action="store_true", help="stop after synthesis")
    a = ap.parse_args(argv)

    if a.cmd == "synth-season":
        from ..engine.environment import synthetic_season
        ds = synthetic_season(size=a.size, cell_km=a.cell_km, days=a.days, seed=a.seed,
                              start=f"{a.start}T00:00")
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        ds.to_netcdf(a.out, engine="h5netcdf")
        print(f"wrote {a.out}: {a.size} x {a.size} cells of {a.cell_km:g} km, {a.days} days")
        return 0

    if a.cmd == "concat":
        ds = concat_maps([_load(p) for p in sorted(a.maps)])
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        ds.to_netcdf(a.out, engine="h5netcdf")
        print(f"wrote {a.out}: {ds.sizes['time']} hours, {str(ds.time.values[0])[:13]} .. "
              f"{str(ds.time.values[-1])[:13]}")
        return 0

    from .pipeline import run_pipeline
    from .scenario import Scenario
    run_pipeline(_load(a.map), Scenario.load(a.scenario), a.out, samples=a.samples,
                 as_samples=a.as_samples, seed=a.seed, missions_b=a.missions_b, every_h=a.every_h,
                 workers=a.workers, reuse=not a.no_reuse, skip_eval=a.skip_eval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
