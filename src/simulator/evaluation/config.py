"""The evaluation config (YAML), validated with pydantic: what to evaluate on
(maps, seeds, starts, metrics, report). Who sails comes from the ``eval-policy``
flags (``evaluation.agents``), how many runs from ``--preset``
(``EvalConfig.with_preset``); ``config.resolved.yaml`` records the config with
its runs. ``EvalConfig.load`` reads a config file, ``EvalConfig.parse`` validates data.

Relative paths in the config are relative to the working directory (the repo
root, like every other command of the project), not to the config file.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import numpy as np
import yaml
from pydantic import (BaseModel, ConfigDict, Field, PositiveFloat, ValidationError,
                      field_validator, model_validator)

from ..utils.jsonio import read_json, stable_hash
from ..utils.maps import sha256_file
from .metrics import REGISTRY

#: runs per map of each ``--preset`` (None = every start x every seed)
PRESETS: dict[str, int | None] = {"dev": 1, "full": 10, "all": None}


class ConfigError(ValueError):
    """The config file (or a flag) is missing, not YAML, or does not validate."""


class MapError(RuntimeError):
    """A map file is missing or fails its checksum."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MapSpec(_Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    description: str = ""                         # what the map tests (shown in the report)
    source: Path                                    # the map file
    sha256: str
    time_limit_h: PositiveFloat | None = None      # stop a mission after this many hours
    seeds: list[int]
    starts: list[str] | None = None                 # departures (ISO, UTC); None = policy default
    scenario: Path | None = None                    # scenario JSON for this map; None = the policy's
    #: from ``--preset``: sail this many (start, seed) runs, the starts in turn and a new
    #: seed each run; None = every start x every seed
    runs: int | None = Field(None, ge=1)

    @field_validator("sha256")
    @classmethod
    def _hex(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", v):
            raise ValueError("must be 64 hex characters (sha256)")
        return v

    @field_validator("seeds", mode="before")
    @classmethod
    def _seed_range(cls, v):
        if isinstance(v, str):
            m = re.fullmatch(r"\s*(\d+)\s*\.\.\s*(\d+)\s*", v)
            if not m or int(m[1]) > int(m[2]):
                raise ValueError("a range must read 'a..b' with a <= b, e.g. '0..9' (inclusive)")
            return list(range(int(m[1]), int(m[2]) + 1))
        return v

    @field_validator("seeds")
    @classmethod
    def _seeds(cls, v: list[int]) -> list[int]:
        if not v:
            raise ValueError("at least one seed")
        if len(set(v)) != len(v):
            raise ValueError("seeds repeat")
        if min(v) < 0:
            raise ValueError("seeds must be >= 0")
        return v

    @field_validator("starts")
    @classmethod
    def _starts(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        if not v:
            raise ValueError("leave 'starts' out instead of giving an empty list")
        out = []
        for s in v:
            try:
                out.append(str(np.datetime64(s, "m")))
            except ValueError as e:
                raise ValueError(f"not an ISO time: {s!r}") from e
        if len(set(out)) != len(out):
            raise ValueError("starts repeat")
        return out

    @field_validator("scenario")
    @classmethod
    def _scenario(cls, v: Path | None) -> Path | None:
        if v is not None and not v.is_file():
            raise ValueError(f"scenario file {v} does not exist")
        return v

    def settings(self) -> dict:
        """The map's scenario JSON as a dict ({} without one, or if the file is missing)."""
        return read_json(self.scenario) if self.scenario and Path(self.scenario).is_file() else {}

    @model_validator(mode="after")
    def _enough_seeds(self) -> MapSpec:
        if self.runs is not None and self.runs > len(self.seeds):
            raise ValueError(f"{self.runs} runs need {self.runs} seeds, the map has {len(self.seeds)}")
        return self

    def path(self) -> Path:
        """The map file, checked against ``sha256``; ``MapError`` if it is missing or differs."""
        if not self.source.is_file():
            raise MapError(f"map {self.id}: {self.source} does not exist")
        got = sha256_file(self.source)
        if got != self.sha256:
            raise MapError(f"map {self.id}: sha256 of {self.source} is {got}, the config expects {self.sha256}")
        return self.source.resolve()

    def episodes(self) -> list[tuple[str | None, int]]:
        """The (start, seed) runs sailed on this map: with ``runs``, run i departs at
        start i mod n with the i-th seed; otherwise every start with every seed. A start
        of None is the policy's default departure."""
        starts = list(self.starts) if self.starts else [None]
        if self.runs is None:
            return [(st, s) for st in starts for s in self.seeds]
        return [(starts[i % len(starts)], self.seeds[i]) for i in range(self.runs)]


class ReportSpec(_Strict):
    title: str = "Policy evaluation"
    author: str = ""
    worst_k: int = Field(5, ge=0)
    worst_by: str = "checkpoint_hits"   # metric that ranks the worst episodes

    @field_validator("worst_by")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in REGISTRY:
            raise ValueError(f"unknown metric {v!r}; known: {', '.join(sorted(REGISTRY))}")
        return v


class EvalConfig(_Strict):
    maps: list[MapSpec] = Field(min_length=1)
    metrics: list[str] = Field(min_length=1)
    report: ReportSpec = ReportSpec()
    #: give every seed its own synthetic forecast errors (forecast seed = episode seed),
    #: so runs differ even where the weather is deterministic and nothing breaks
    forecast_per_seed: bool = False

    @field_validator("metrics")
    @classmethod
    def _metrics(cls, v: list[str]) -> list[str]:
        bad = [m for m in v if m not in REGISTRY]
        if bad:
            raise ValueError(f"unknown metric(s) {bad}; known: {', '.join(sorted(REGISTRY))}")
        if len(set(v)) != len(v):
            raise ValueError("metrics repeat")
        return v

    @model_validator(mode="after")
    def _unique(self) -> EvalConfig:
        ids = [m.id for m in self.maps]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"map ids repeat: {dup}")
        return self

    # --- reading -------------------------------------------------------------------
    @classmethod
    def parse(cls, data: object, where: str = "config") -> EvalConfig:
        """Validate ``data``; ``ConfigError`` lists each problem with its field path
        (e.g. ``maps.0.sha256: ...``)."""
        try:
            return cls.model_validate(data)
        except ValidationError as e:
            problems = [f"  {'.'.join(str(p) for p in err['loc']) or '(top level)'}: {err['msg']}"
                        for err in e.errors()]
            raise ConfigError(f"{where} is not valid:\n" + "\n".join(problems)) from None

    @classmethod
    def load(cls, path: str | Path) -> EvalConfig:
        """Read and validate a config file."""
        path = Path(path)
        if not path.is_file():
            raise ConfigError(f"config file {path} does not exist")
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise ConfigError(f"{path} is not valid YAML: {e}") from None
        return cls.parse(data, str(path))

    # --- derived configs ----------------------------------------------------------
    def select_maps(self, ids: list[str]) -> EvalConfig:
        """The same config with only the maps ``ids`` (``--maps``)."""
        known = [m.id for m in self.maps]
        bad = [i for i in ids if i not in known]
        if bad:
            raise ConfigError(f"--maps: unknown map id(s) {bad}; the config has {known}")
        return self.model_copy(update={"maps": [m for m in self.maps if m.id in ids]})

    def with_preset(self, preset: str) -> EvalConfig:
        """The runs per map of a preset (``--preset``): ``dev`` one run (the first start,
        the first seed), ``full`` 10 runs (the starts in turn, a new seed each), ``all``
        every start with every seed."""
        if preset not in PRESETS:
            raise ConfigError(f"--preset {preset!r}: choose one of {', '.join(PRESETS)}")
        data = self.dump()
        for m in data["maps"]:
            m["runs"] = PRESETS[preset]
        return EvalConfig.parse(data, f"the preset {preset!r}")

    # --- facts ----------------------------------------------------------------------
    def map_files(self, log: Callable[[str], None] = print) -> dict[str, Path]:
        """Map id -> its checked file (``MapSpec.path``); ``MapError`` on the first bad map."""
        out = {}
        for spec in self.maps:
            out[spec.id] = spec.path()
            log(f"  map {spec.id}: {out[spec.id]} (sha256 ok)")
        return out

    def map(self, map_id: str) -> MapSpec:
        """The map ``map_id``; ``ConfigError`` if the config has no such map."""
        for m in self.maps:
            if m.id == map_id:
                return m
        raise ConfigError(f"no map {map_id!r}; the evaluation has {', '.join(m.id for m in self.maps)}")

    def dump(self) -> dict:
        return self.model_dump(mode="json")

    def config_hash(self) -> str:
        """sha256 of the resolved config (canonical JSON)."""
        return stable_hash(self.dump())
