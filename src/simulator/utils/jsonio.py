"""JSON output of results that contain numpy values."""

from __future__ import annotations

import numpy as np


def to_json(o):
    """``default`` for ``json.dump``: numpy numbers and bools become Python ones,
    arrays lists, anything else (e.g. ``datetime64``) its ``str``."""
    if isinstance(o, (np.integer, np.floating, np.bool_)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)
