"""The expected best paths: what an ideal sailor with the true weather would do on the
test maps (``mapgen.testmaps``, the benchmark maps included), the reference the report
measures the policy's time against.

``BestPaths.run`` finds, for each map of the config that is a test map (its id is a
test map's name and its title says so), the expected best path of every departure the
evaluation sails (``BehaviourMap.best_path``, ``mapgen.paths.search``) and writes them
to ``out/bestpaths.json``. A search takes seconds to a minute, so each is cached by the
map file's sha256 and the departure (default ``data/results/eval/_bestpaths``); maps
without a test map (Melissa) are skipped.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ..engine.environment import Environment
from ..mapgen.testmaps import behaviour_maps
from ..utils.jsonio import read_json, write_json
from ..utils.maps import load_map
from .config import EvalConfig
from .folder import EvalFolder


class BestPaths:
    """The expected best paths of the test maps of ``cfg``, written into ``folder``."""

    def __init__(self, cfg: EvalConfig, folder: EvalFolder, cache: Path | None = None,
                 log: Callable[[str], None] = print):
        self.cfg, self.folder, self.log = cfg, folder, log
        self.cache = Path(cache) if cache is not None else folder.root.resolve().parent / "_bestpaths"

    def run(self) -> dict:
        """{map id: {departure: {hours, wait_h, events, xy}}} (``hours`` None: no safe route
        fits in the time limit); also ``out/bestpaths.json``."""
        known = {tm.name: tm for tm in behaviour_maps()}
        files = self.folder.maps()
        out: dict[str, dict] = {}
        for spec in self.cfg.maps:
            tm = known.get(spec.id)
            starts = sorted({s for s, _ in spec.episodes() if s})
            if tm is None or not starts:
                continue
            env = None
            for start in starts:
                f = self.cache / f"{spec.sha256[:16]}_{start.replace(':', '').replace('-', '')}.json"
                if f.is_file():
                    out.setdefault(spec.id, {})[start] = read_json(f)
                    continue
                if env is None:
                    ds = load_map(files[spec.id])
                    if not str(ds.attrs.get("title", "")).startswith(f"formal-sailor test map {spec.id} ["):
                        self.log(f"  {spec.id}: not the test map of that name, no best path")
                        break
                    env = Environment(ds)
                p = tm.best_path(env, start)
                row = (dict(hours=None, wait_h=None, events=None, xy=[]) if p is None else
                       dict(hours=round(p.total_h, 3), wait_h=round(float(p.wait_h), 3),
                            events=round(float(p.events), 6), xy=[[round(float(x), 3), round(float(y), 3)]
                                                                  for x, y in p.xy]))
                f.parent.mkdir(parents=True, exist_ok=True)
                write_json(f, row)
                out.setdefault(spec.id, {})[start] = row
                self.log(f"  best path {spec.id} {start}: "
                         + ("none fits" if p is None else f"{p.total_h:.1f} h"))
        write_json(self.folder.bestpaths_file, out)
        return out
