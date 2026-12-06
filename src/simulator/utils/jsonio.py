"""JSON files and JSON output of results that contain numpy values."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np


def to_json(o):
    """``default`` for ``json.dump``: numpy numbers and bools become Python ones,
    arrays lists, anything else (e.g. ``datetime64``) its ``str``."""
    if isinstance(o, (np.integer, np.floating, np.bool_)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def read_json(path):
    """The JSON value in the file ``path`` (UTF-8)."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, obj, indent: int | None = 2, sort_keys: bool = False, default=None,
               end: str = "") -> None:
    """Write ``obj`` to ``path`` as UTF-8 JSON (``json.dumps`` options; ``default=to_json``
    for results with numpy values), followed by ``end``."""
    Path(path).write_text(json.dumps(obj, indent=indent, sort_keys=sort_keys, default=default) + end,
                          encoding="utf-8")


def stable_hash(obj, n: int | None = None, algo: str = "sha256", default=None) -> str:
    """Hex digest of ``obj`` as JSON with sorted keys (the same for equal dicts in any
    key order), cut to ``n`` characters: the cache keys and file tags."""
    text = json.dumps(obj, sort_keys=True, default=default)
    return hashlib.new(algo, text.encode()).hexdigest()[:n]


def read_jsonl(path) -> list:
    """The objects of a JSON-lines file, one per non-empty line."""
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path, rows, sort_keys: bool = True) -> None:
    """Write ``rows`` as JSON lines, one object per line."""
    Path(path).write_text("".join(json.dumps(r, sort_keys=sort_keys) + "\n" for r in rows), encoding="utf-8")
