"""``eval-maps``: write the test maps, list them, or play their expected best paths."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import behaviour_maps
from .build import build_all


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="eval-maps",
                                description="Write the synthetic test maps of eval-policy, their "
                                            "scenarios and an evaluation config (no network).")
    p.add_argument("--maps-dir", type=Path, default=Path("data/maps/eval"))
    p.add_argument("--scenarios-dir", type=Path, default=Path("data/scenarios/eval"))
    p.add_argument("--config", type=Path, default=Path("data/scenarios/eval_testmaps.yaml"))
    p.add_argument("--only", help="comma-separated map names (the opt-in maps heavy_sea, borderline_gust only this way)")
    p.add_argument("--play", metavar="NAME", help="animate one map (or all) with the expected best path, then exit")
    p.add_argument("--save", type=Path, help="with --play: write an .mp4, .gif or .png instead of opening a window")
    p.add_argument("--list", action="store_true", help="print the maps and what they test")
    a = p.parse_args(argv)
    if a.list:
        for tm in behaviour_maps(opt_in=True):
            print(f"{tm.name}\n  tests:    {tm.purpose}\n  expected: {tm.expected}\n"
                  + "\n".join("    " + r for r in tm.layout))
        return 0
    if a.play:
        from ..paths.playback import play
        maps = {m.name: m for m in behaviour_maps()}
        if a.play != "all":
            maps.update({m.name: m for m in behaviour_maps(opt_in=True)})
        if a.play != "all" and a.play not in maps:
            p.error(f"unknown map {a.play!r}; known: all, {', '.join(maps)}")
        play(list(maps.values()) if a.play == "all" else maps[a.play], a.save)
        return 0
    only = [s.strip() for s in a.only.split(",")] if a.only else None
    build_all(a.maps_dir, a.scenarios_dir, a.config, only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
