"""Stage 1: resolve the config's maps to verified local files."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests

from .config import EvalConfig, MapSpec

DEFAULT_CACHE = Path("data/cache/eval_maps")


class MapError(RuntimeError):
    """A map is missing, could not be downloaded, or fails its checksum."""


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def _download(url: str, dest: Path, log: Callable[[str], None]) -> None:
    log(f"  downloading {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for b in r.iter_content(1 << 20):
                    f.write(b)
        os.replace(tmp, dest)
    except requests.RequestException as e:
        tmp.unlink(missing_ok=True)
        raise MapError(f"download of {url} failed: {e}") from None


def resolve_map(spec: MapSpec, cache_dir: Path = DEFAULT_CACHE,
                log: Callable[[str], None] = print) -> Path:
    """The verified local file of ``spec``: the source itself if it is a local
    path (or ``file://`` URL), else ``cache_dir/<sha256>.nc``, downloaded if
    missing. ``MapError`` on a missing file or a checksum mismatch."""
    url = urlparse(spec.source)
    if url.scheme in ("http", "https"):
        path = cache_dir / f"{spec.sha256}.nc"
        if path.exists() and sha256_file(path) != spec.sha256:
            log(f"  {path} is corrupt, downloading again")
            path.unlink()
        if not path.exists():
            _download(spec.source, path, log)
    elif url.scheme == "file":
        path = Path(unquote(url.path))
    elif url.scheme in ("", ) or len(url.scheme) == 1:      # plain path (or a Windows drive)
        path = Path(spec.source)
    else:
        raise MapError(f"map {spec.id}: unsupported source {spec.source!r} "
                       "(use a path, file:// or http(s)://)")
    if not path.is_file():
        raise MapError(f"map {spec.id}: {path} does not exist")
    got = sha256_file(path)
    if got != spec.sha256:
        raise MapError(f"map {spec.id}: sha256 of {path} is {got}, the config expects {spec.sha256}")
    return path


def resolve_maps(cfg: EvalConfig, out: Path, cache_dir: Path = DEFAULT_CACHE,
                 log: Callable[[str], None] = print) -> dict[str, Path]:
    """Resolve every map and write ``out/maps/resolved.json``
    (id -> path, sha256, source). Raises ``MapError`` on the first failure."""
    resolved = {}
    for spec in cfg.maps:
        resolved[spec.id] = resolve_map(spec, cache_dir, log).resolve()
        log(f"  map {spec.id}: {resolved[spec.id]} (sha256 ok)")
    (out / "maps").mkdir(parents=True, exist_ok=True)
    (out / "maps" / "resolved.json").write_text(json.dumps(
        {s.id: {"path": str(resolved[s.id]), "sha256": s.sha256, "source": s.source}
         for s in cfg.maps}, indent=2), encoding="utf-8")
    return resolved


def load_resolved(out: Path) -> dict[str, Path]:
    f = out / "maps" / "resolved.json"
    if not f.exists():
        raise MapError(f"{f} is missing: run without --skip-run first")
    return {k: Path(v["path"]) for k, v in json.loads(f.read_text(encoding="utf-8")).items()}
