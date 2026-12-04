"""The evaluation config (YAML), validated with pydantic.

Relative paths in the config are relative to the working directory (the repo
root, like every other command of the project), not to the config file.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

import numpy as np
import yaml
from pydantic import (BaseModel, ConfigDict, Field, PositiveFloat, ValidationError,
                      field_validator, model_validator)

from .metrics import REGISTRY

POLICY = "policy"           # agent name of the evaluated policy


class ConfigError(ValueError):
    """The config file is missing, not YAML, or does not validate."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckpointSpec(_Strict):
    x_km: float
    y_km: float


class MapSpec(_Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    description: str = ""                         # what the map tests (shown in the report)
    source: str                                     # local path, file:// or http(s):// URL
    sha256: str
    time_limit_h: PositiveFloat | None = None      # stop a mission after this many hours
    checkpoints: list[CheckpointSpec] | None = None  # override the scenario's checkpoints
    seeds: list[int]
    starts: list[str] | None = None                 # departures (ISO, UTC); None = policy default
    scenario: Path | None = None                    # scenario JSON for this map; None = the policy's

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

    def start_labels(self) -> list[str | None]:
        return list(self.starts) if self.starts else [None]


class BaselineSpec(_Strict):
    name: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    policy: Path | None = None          # another policy folder
    controller: str | None = None       # a comparison controller of the evaluated policy's planner
    cached_results: Path | None = None  # rollouts/<name> of an earlier evaluation
    # planner settings laid over each map's scenario (another configuration of a policy)
    settings: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _one(self) -> BaselineSpec:
        if (self.policy is None) == (self.controller is None):
            raise ValueError("give exactly one of 'policy' (a folder) or 'controller' (a name)")
        if self.settings is not None and self.policy is None:
            raise ValueError("'settings' configure a 'policy' baseline; a controller has none")
        if self.settings is not None and not self.settings:
            raise ValueError("leave 'settings' out instead of giving an empty mapping")
        if self.name == POLICY:
            raise ValueError(f"the name {POLICY!r} is reserved for the evaluated policy")
        if self.policy is not None and not self.policy.is_dir():
            raise ValueError(f"policy folder {self.policy} does not exist")
        return self


class ReportSpec(_Strict):
    title: str = "Policy evaluation"
    author: str = ""
    output: Literal["pdf"] = "pdf"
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
    baselines: list[BaselineSpec] = []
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
        for what, names in (("map id", [m.id for m in self.maps]),
                            ("baseline name", [b.name for b in self.baselines])):
            dup = sorted({n for n in names if names.count(n) > 1})
            if dup:
                raise ValueError(f"{what}s repeat: {dup}")
        return self

    def select_maps(self, ids: list[str]) -> EvalConfig:
        """The same config with only the maps ``ids`` (``--maps``)."""
        known = [m.id for m in self.maps]
        bad = [i for i in ids if i not in known]
        if bad:
            raise ConfigError(f"--maps: unknown map id(s) {bad}; the config has {known}")
        return self.model_copy(update={"maps": [m for m in self.maps if m.id in ids]})

    def dump(self) -> dict:
        return self.model_dump(mode="json")

    def config_hash(self) -> str:
        """sha256 of the resolved config (canonical JSON)."""
        return hashlib.sha256(json.dumps(self.dump(), sort_keys=True).encode()).hexdigest()


def _format(e: ValidationError) -> str:
    lines = []
    for err in e.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "(top level)"
        lines.append(f"  {loc}: {err['msg']}")
    return "\n".join(lines)


def parse_config(data: object, where: str = "config") -> EvalConfig:
    try:
        return EvalConfig.model_validate(data)
    except ValidationError as e:
        raise ConfigError(f"{where} is not valid:\n{_format(e)}") from None


def load_config(path: str | Path) -> EvalConfig:
    """Load and validate a config; ``ConfigError`` lists every problem with its
    field path (e.g. ``maps.0.sha256``)."""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"config file {path} does not exist")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"{path} is not valid YAML: {e}") from None
    return parse_config(data, str(path))
