"""Who sails in an evaluation, chosen with the ``eval-policy`` flags: the evaluated
policy (``--policy``, its settings ``--settings policy=...``), other policy
configurations (``--compare NAME=FOLDER``, ``--settings NAME=...``) and the
comparison controllers of the policy's planner (``--baselines``). The list is
saved as ``out/agents.json`` (``EvalFolder.save_agents``).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from ..utils.jsonio import read_json, write_json
from ..utils.maps import sha256_file
from ..viewer.policies import PolicySource
from .config import ConfigError, MapSpec

if TYPE_CHECKING:
    from .folder import EvalFolder

POLICY = "policy"           # agent name of the evaluated policy
# part of every cache key; raise it when the rollouts save something else for the same episode
ROLLOUT_VERSION = 6


def package_version() -> str:
    try:
        return version("formal-sailor")
    except PackageNotFoundError:
        return "unknown"


def _file_hash(p: Path | None) -> str | None:
    return sha256_file(p) if p and p.is_file() else None


@dataclass(frozen=True)
class Agent:
    """One thing that sails: a policy folder (the evaluated one or a ``--compare``
    configuration) or a comparison controller of the evaluated policy's planner."""
    name: str
    folder: Path                     # the policy folder its planner's source loads
    controller: str | None = None    # a comparison controller of that source
    settings: dict | None = field(default=None, hash=False)   # laid over the map's scenario
    #: an earlier policy absorbed from another evaluation (``history``): its folder, the git
    #: commit and dirty flag, the date and its name there; None = sails in this run
    origin: dict | None = field(default=None, hash=False)

    @property
    def is_policy(self) -> bool:
        return self.name == POLICY

    @property
    def is_own(self) -> bool:
        """A policy of ours (a folder), not a baseline controller."""
        return self.controller is None

    @property
    def is_earlier(self) -> bool:
        """An earlier policy: its episodes were copied from another evaluation, not sailed."""
        return self.origin is not None

    @property
    def group(self) -> str:
        """``policy`` (the evaluated one and the ``--compare`` configurations sailed now),
        ``earlier`` or ``baseline``: the order of every table of the report."""
        return "earlier" if self.is_earlier else "policy" if self.is_own else "baseline"

    @property
    def label(self) -> str:
        """The name the report shows."""
        if self.is_policy:
            return self.folder.name                   # drawn bold in the report
        return self.name if self.controller in (None, self.name) else f"{self.name} ({self.controller})"

    # --- from the flags, to and from agents.json --------------------------------------
    @classmethod
    def from_flags(cls, policy: Path, src: PolicySource, compare: list[str] = (),
                   settings: list[str] = (), baselines: str = "") -> list[Agent]:
        """The policy, the ``--compare`` folders (in flag order), then the ``--baselines``
        controllers (``all`` = every comparison of ``src``); ``ConfigError`` on a bad flag."""
        def split(flag: str, value: str) -> tuple[str, str]:
            name, sep, rest = value.partition("=")
            if not sep or not name.strip() or not rest.strip():
                raise ConfigError(f"{flag} {value!r}: expected NAME=...")
            return name.strip(), rest.strip()

        folders = {POLICY: policy}
        for value in compare:
            name, folder = split("--compare", value)
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name in folders:
                raise ConfigError(f"--compare {name!r}: names are letters, digits, '_.-', unique, not {POLICY!r}")
            if not Path(folder).is_dir():
                raise ConfigError(f"--compare {name}: policy folder {folder} does not exist")
            folders[name] = Path(folder)
        laid: dict[str, dict] = {}
        for value in settings:
            name, text = split("--settings", value)
            try:
                mapping = yaml.safe_load(text)
            except yaml.YAMLError as e:
                raise ConfigError(f"--settings {name}: not YAML: {e}") from None
            if not isinstance(mapping, dict) or not mapping:
                raise ConfigError(f"--settings {name}: expected a mapping such as {{window_days: 5}}, got {text!r}")
            if name not in folders:
                raise ConfigError(f"--settings {name}: no agent of that name; use '{POLICY}' or a --compare "
                                  f"name ({', '.join(list(folders)[1:]) or 'none given'})")
            laid[name] = {**laid.get(name, {}), **mapping}
        known = list(getattr(src, "comparisons", ()))
        chosen = known if baselines.strip() == "all" else [c.strip() for c in baselines.split(",") if c.strip()]
        bad = [c for c in chosen if c not in known or c in folders]
        if bad:
            raise ConfigError(f"--baselines: unknown controller(s) {bad}; {src.name} has {', '.join(known) or 'none'}")
        return ([cls(n, f.resolve(), settings=laid.get(n)) for n, f in folders.items()]
                + [cls(c, policy.resolve(), c) for c in dict.fromkeys(chosen)])

    def to_json(self) -> dict:
        return {**asdict(self), "folder": str(self.folder)}

    @classmethod
    def from_json(cls, d: dict) -> Agent:
        return cls(**{**d, "folder": Path(d["folder"])})

    # --- what it sails ------------------------------------------------------------------
    def scenario(self, spec: MapSpec, folder: EvalFolder) -> Path | None:
        """The scenario JSON this agent sails on the map: the map's ``scenario`` with the
        agent's ``settings`` laid over it (written to ``folder``, ``scenarios/<agent>__<map>.json``).
        None = the policy folder's own scenario."""
        if not self.settings:
            return spec.scenario.resolve() if spec.scenario else None
        if spec.scenario:
            sc = read_json(spec.scenario)
        else:
            summary = self.folder / "summary.json"
            if not summary.exists():
                raise ValueError(f"map {spec.id}: settings for {self.name} need a 'scenario' file, "
                                 f"{self.folder} has no summary.json to take it from")
            sc = read_json(summary)["scenario"]
        f = folder.scenario_path(self.name, spec.id)
        f.parent.mkdir(parents=True, exist_ok=True)
        write_json(f, {**sc, **self.settings})
        return f.resolve()

    def key(self, spec: MapSpec, scenario: Path | None, code: str, forecast_per_seed: bool = False) -> dict:
        """Everything this agent's rollouts on ``spec`` depend on."""
        return dict(forecast_per_seed=forecast_per_seed, agent=self.name, folder=str(self.folder),
                    controller=self.controller, policy_summary=_file_hash(self.folder / "summary.json"),
                    map_sha256=spec.sha256, seeds=spec.seeds, starts=spec.starts, runs=spec.runs,
                    time_limit_h=spec.time_limit_h, scenario=_file_hash(scenario),
                    version=package_version(), code=code, rollouts=ROLLOUT_VERSION)
