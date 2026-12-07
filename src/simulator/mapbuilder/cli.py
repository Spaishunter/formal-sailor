"""Command line: ``sailor-map build | forecasts | preview | animate``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import fetch as F
from ..utils.maps import load_map
from .build import DEFAULT_DATA_DIR, CoverageError, build_map
from .copernicus import CopernicusError
from .landmask import DEFAULT_LAND_THRESHOLD


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sailor-map", description="Sail-drone map builder")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="fetch data and build a map dataset (.nc)")
    b.add_argument("--start", required=True, help="start date YYYY-MM-DD (UTC)")
    b.add_argument("--end", required=True, help="end date YYYY-MM-DD (UTC, inclusive)")
    b.add_argument("--lat", type=float, required=True, help="centre latitude")
    b.add_argument("--lon", type=float, required=True, help="centre longitude")
    b.add_argument("--cell-km", type=float, required=True, help="cell size in km")
    b.add_argument("--size", type=int, required=True, help="map size N (N x N cells)")
    b.add_argument("--size-y", type=int, default=None,
                   help="rows of a rectangular map: N wide x SIZE_Y high (default: square)")
    b.add_argument("--step-hours", type=int, default=1, help="time step in hours (default 1)")
    b.add_argument("--out", type=Path, help="output .nc path (default data/maps/<auto>.nc)")
    b.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR,
                   help="directory for maps/ and cache/ (default ./data)")
    b.add_argument("--cache", type=Path,
                   help="cache: HTTP cache file for open-meteo (default "
                        "<data-dir>/cache/open_meteo.sqlite), download folder for copernicus "
                        "(default <data-dir>/cache/copernicus)")
    b.add_argument("--land-threshold", type=float, default=DEFAULT_LAND_THRESHOLD,
                   help="cell is land if its land fraction exceeds this (default 0.5)")
    b.add_argument("--batch-size", type=int, default=F.DEFAULT_BATCH_SIZE,
                   help="locations per API request (default 100)")
    b.add_argument("--dry-run", action="store_true", help="print the fetch plan only")
    b.add_argument("--provider", choices=("open-meteo", "copernicus"), default="open-meteo",
                   help="open-meteo: point API with a call quota (default); copernicus: "
                        "bulk boxes from ERA5 + Copernicus Marine (free accounts needed)")

    f = sub.add_parser("forecasts", help="fetch the archived forecasts for a map: wind from "
                       "Open-Meteo Previous Runs (<map>_forecasts.nc), or wind, gusts, waves and "
                       "currents from ECMWF Open Data (--provider ecmwf, <map>_forecasts_ecmwf.nc)")
    f.add_argument("map", type=Path)
    f.add_argument("--provider", choices=("open-meteo", "ecmwf"), default="open-meteo",
                   help="open-meteo: GFS wind, rate-limited (default); ecmwf: IFS wind, gusts, "
                        "waves and currents from the public archive, no quota (needs '.[ecmwf]')")
    f.add_argument("--with-currents", action="store_true",
                   help="ecmwf: also archive the IFS surface currents (ocean model only, no tides or "
                        "Stokes drift, unlike the maps' Copernicus currents; default: synthetic)")
    f.add_argument("--max-lead-day", type=int, default=None,
                   help="lead days 0..N (default 3 for open-meteo, 7 for ecmwf)")
    f.add_argument("--out", type=Path, help="output .nc (default <map>_forecasts.nc, "
                                            "<map>_forecasts_ecmwf.nc with --provider ecmwf)")
    f.add_argument("--cache", type=Path, help="open-meteo: HTTP cache file (default <map dir>/../cache/"
                                              "open_meteo.sqlite); ecmwf: download folder (default "
                                              "<map dir>/../cache/ecmwf_open_data)")
    f.add_argument("--dry-run", action="store_true", help="print the fetch plan only")

    v = sub.add_parser("preview", help="render one time step to PNG")
    v.add_argument("map", type=Path)
    g = v.add_mutually_exclusive_group()
    g.add_argument("--time", help="ISO time, e.g. 2025-03-05T12:00 (nearest step is used)")
    g.add_argument("--index", type=int, help="time index (default 0)")
    v.add_argument("--out", type=Path, help="output PNG (default next to the map)")

    a = sub.add_parser("animate", help="render the whole date range to GIF or MP4")
    a.add_argument("map", type=Path)
    a.add_argument("--out", type=Path, help="output .gif or .mp4 (default next to the map)")
    a.add_argument("--every", type=int, default=1, help="use every k-th time step")
    a.add_argument("--fps", type=int, default=8)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.cmd == "build":
            build_map(args.start, args.end, args.lat, args.lon, args.cell_km, args.size,
                      args.step_hours, out=args.out, data_dir=args.data_dir,
                      cache_path=args.cache, land_threshold=args.land_threshold,
                      batch_size=args.batch_size, dry_run=args.dry_run,
                      provider=args.provider, size_y=args.size_y)
        elif args.cmd == "forecasts":
            if args.provider == "ecmwf":
                from .ecmwf_forecasts import DEFAULT_MAX_LEAD_DAY, build_ecmwf_forecasts
                lead = DEFAULT_MAX_LEAD_DAY if args.max_lead_day is None else args.max_lead_day
                build_ecmwf_forecasts(args.map, max_lead_day=lead, out=args.out,
                                      cache_dir=args.cache, dry_run=args.dry_run,
                                      currents=args.with_currents)
            else:
                from .forecasts import build_forecasts
                build_forecasts(args.map, max_lead_day=3 if args.max_lead_day is None else args.max_lead_day,
                                out=args.out, cache_path=args.cache, dry_run=args.dry_run)
        elif args.cmd == "preview":
            from .preview import plot_step
            ds = load_map(args.map)
            out = args.out or args.map.with_name(args.map.stem + "_preview.png")
            print(f"Saved {plot_step(ds, out, time=args.time, index=args.index)}")
        elif args.cmd == "animate":
            from .preview import animate
            ds = load_map(args.map)
            out = args.out or args.map.with_suffix(".gif")
            print(f"Saved {animate(ds, out, every=args.every, fps=args.fps)}")
    except (CoverageError, F.BudgetExceeded, F.OpenMeteoError, CopernicusError, ValueError,
            IndexError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
