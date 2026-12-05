"""Sparse transition matrices in ``.npz`` files: a CSR matrix as the arrays
``<prefix>_data``, ``_indices``, ``_indptr`` and ``_shape`` (the models of
``planner.estimate`` and ``rhplan.base.abstraction``)."""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp


def csr_arrays(prefix: str, m: sp.csr_matrix, values: bool = True, dtype=None) -> dict:
    """The arrays that store ``m`` under ``prefix``; ``values=False`` stores only the
    pattern (a support matrix), ``dtype`` converts the values."""
    out = {f"{prefix}_indices": m.indices, f"{prefix}_indptr": m.indptr,
           f"{prefix}_shape": np.array(m.shape)}
    if values:
        out[f"{prefix}_data"] = m.data if dtype is None else m.data.astype(dtype)
    return out


def csr_from(z, prefix: str) -> sp.csr_matrix:
    """The matrix ``csr_arrays`` stored under ``prefix`` in ``z`` (an open ``.npz``);
    a pattern without values comes back as a bool matrix of ones."""
    ind = z[f"{prefix}_indices"]
    key = f"{prefix}_data"
    data = z[key] if key in z.files else np.ones(ind.size, bool)
    return sp.csr_matrix((data, ind, z[f"{prefix}_indptr"]), shape=tuple(z[f"{prefix}_shape"]))
