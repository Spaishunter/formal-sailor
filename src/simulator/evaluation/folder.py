"""The output folder of one evaluation: every stage reads and writes through it.

    out/config.resolved.yaml          the validated config with its runs
    out/agents.json                   who sails (from the flags)
    out/run.json                      provenance, stage times, counts, status
    out/maps/resolved.json            map id -> verified local file
    out/scenarios/<agent>__<map>.json a map's scenario with an agent's settings
    out/rollouts/<agent>/<map>/       trajectories, episodes.jsonl, key.json
    out/metrics/*.parquet             episode metrics and statistics
    out/report/                       report.qmd and your notes
    out/watch.sh                      the runs, re-sailed in the viewer
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import polars as pl
import yaml

from ..utils.jsonio import read_json, read_jsonl, write_json, write_jsonl
from ..viewer import planrecords
from .agents import GROUPS, Agent
from .config import EvalConfig, MapError
from .episodes import EpisodeStore

@dataclass(frozen=True)
class EvalFolder:
    root: Path

    # --- layout ------------------------------------------------------------------
    @property
    def config_file(self) -> Path:
        return self.root / "config.resolved.yaml"

    @property
    def agents_file(self) -> Path:
        return self.root / "agents.json"

    @property
    def run_file(self) -> Path:
        return self.root / "run.json"

    @property
    def maps_file(self) -> Path:
        return self.root / "maps" / "resolved.json"

    @property
    def rollouts(self) -> Path:
        return self.root / "rollouts"

    @property
    def store(self) -> EpisodeStore:
        """The episodes' files below ``rollouts/`` (``episodes.EpisodeStore``)."""
        return EpisodeStore(self.rollouts)

    @property
    def report_dir(self) -> Path:
        return self.root / "report"

    @property
    def watch_file(self) -> Path:
        return self.root / "watch.sh"

    def group(self, agent: str, map_id: str) -> Path:
        """The rollouts of one agent on one map."""
        return self.rollouts / agent / map_id

    def scenario_path(self, agent: str, map_id: str) -> Path:
        return self.root / "scenarios" / f"{agent}__{map_id}.json"

    @property
    def history_file(self) -> Path:
        return self.root / "history.json"

    @property
    def bestpaths_file(self) -> Path:
        return self.root / "bestpaths.json"

    def table_path(self, name: str) -> Path:
        return self.root / "metrics" / f"{name}.parquet"

    @staticmethod
    def episode_id(start: str | None, seed: int) -> str:
        """``<start>_s<seed>``, the file name of an episode (``default`` = the policy's start)."""
        s = "default" if start is None else start.replace(":", "").replace("-", "")
        return f"{s}_s{seed}"

    def trajectory_rel(self, agent: str, map_id: str, start: str | None, seed: int) -> str:
        """The trajectory's path below ``rollouts/`` (as the episode meta rows store it)."""
        return f"{agent}/{map_id}/{self.episode_id(start, seed)}.parquet"

    #: the files beside a trajectory (``<start>_s<seed>_<kind>.parquet``), the plan records'
    #: (``viewer.planrecords.SIDES``): ``states``, ``values``, ``windows``
    SIDES = planrecords.SIDES

    def side_file(self, rel: str, kind: str) -> Path:
        """The ``kind`` file (one of ``SIDES``) beside the trajectory ``rel``."""
        return self.store.side_file(rel, kind)

    def read_group(self, agent: str, map_id: str) -> list[dict] | None:
        """The episode meta rows of one agent on one map, None if it never sailed there."""
        f = self.group(agent, map_id) / "episodes.jsonl"
        return read_jsonl(f) if f.is_file() else None

    def write_group(self, agent: str, map_id: str, metas: list[dict]) -> None:
        """Write the episode meta rows of one agent on one map, sorted by (start, seed)."""
        write_jsonl(self.group(agent, map_id) / "episodes.jsonl",
                    sorted(metas, key=lambda m: (m["start"], m["seed"])))

    # --- reading and writing ---------------------------------------------------------
    def is_eval(self) -> bool:
        return self.config_file.is_file() and self.run_file.is_file()

    def config(self) -> EvalConfig:
        if not self.is_eval():
            raise ValueError(f"{self.root} is not an eval-policy output folder "
                             f"({self.config_file.name} or {self.run_file.name} is missing)")
        return EvalConfig.parse(yaml.safe_load(self.config_file.read_text(encoding="utf-8")),
                                str(self.config_file))

    def save_config(self, cfg: EvalConfig) -> None:
        """Write ``config.resolved.yaml`` with absolute file paths, so it reads back from
        any working directory (Quarto renders the report from ``report/``)."""
        data = cfg.dump()
        for m in data["maps"]:
            for k in ("source", "scenario"):
                if m[k]:
                    m[k] = str(Path(m[k]).resolve())
        self.root.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def sailed_agents(self) -> list[Agent]:
        """Who sails in this evaluation, as ``save_agents`` wrote it (the policy first). Policies
        absorbed from other evaluations are not among them (``agents.json`` of early December
        2026 also listed them; they come from ``history.json``)."""
        if not self.agents_file.exists():
            raise FileNotFoundError(f"{self.agents_file} is missing: run without --skip-run first")
        return [a for a in map(Agent.from_json, read_json(self.agents_file)) if not a.is_earlier]

    def agents(self) -> list[Agent]:
        """Every agent of the evaluation in the report's order (``GROUPS``): the policies
        sailed now (the evaluated one first), the earlier policies (``history.json``,
        ``History.absorb``), then the baselines."""
        earlier = read_json(self.history_file).get("absorbed", []) if self.history_file.is_file() else []
        everyone = self.sailed_agents() + [Agent.from_history(r) for r in earlier]
        return sorted(everyone, key=lambda a: GROUPS.index(a.group))

    def save_agents(self, agents: list[Agent]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        write_json(self.agents_file, [a.to_json() for a in agents])

    def run_info(self) -> dict:
        """``run.json``, or {} before the first run."""
        return read_json(self.run_file) if self.run_file.exists() else {}

    def save_run_info(self, info: dict) -> None:
        write_json(self.run_file, info)

    def maps(self) -> dict[str, Path]:
        """Map id -> the verified local file (written by the maps stage)."""
        if not self.maps_file.exists():
            raise MapError(f"{self.maps_file} is missing: run without --skip-run first")
        return {k: Path(v["path"]) for k, v in read_json(self.maps_file).items()}

    def save_maps(self, cfg: EvalConfig, paths: dict[str, Path]) -> None:
        self.maps_file.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.maps_file, {s.id: {"path": str(paths[s.id]), "sha256": s.sha256,
                                            "source": str(s.source)} for s in cfg.maps})

    def episodes(self, cfg: EvalConfig) -> list[dict]:
        """Every episode meta row of the agents on the config's maps, in a fixed order;
        ``FileNotFoundError`` if a group was never sailed (earlier policies may lack maps)."""
        rows = []
        for a in self.agents():
            for spec in cfg.maps:
                got = self.read_group(a.name, spec.id)
                if got is None:
                    if a.is_earlier:            # an earlier policy need not cover every map
                        continue
                    raise FileNotFoundError(f"no rollouts for {a.name} on {spec.id} "
                                            f"({self.group(a.name, spec.id) / 'episodes.jsonl'})")
                rows += got
        return rows

    def trajectory(self, rel: str, columns: list[str] | None = None) -> pl.DataFrame:
        return self.store.trajectory(rel, columns)

    def table(self, name: str) -> pl.DataFrame:
        return pl.read_parquet(self.table_path(name))

    def save_table(self, name: str, df: pl.DataFrame) -> None:
        self.table_path(name).parent.mkdir(parents=True, exist_ok=True)
        df.write_parquet(self.table_path(name))
