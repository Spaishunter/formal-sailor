"""Process pools for the evaluations, on every platform.

Workers read their setup (environment, scenario, models, ...) from the module
dict ``shared`` instead of pickling it with every task. With the fork start
method (Linux, macOS) the workers inherit it; Windows has no fork, so with
spawn ``shared`` is pickled once per worker and installed by ``_init_worker``.
Objects that hold large caches should leave them out of their pickle
(``__getstate__``, e.g. ``rhplan.base.planner.ModelStore``).
"""

from __future__ import annotations

import multiprocessing as mp
from collections.abc import Callable, Iterable

shared: dict = {}


def _init_worker(state: dict) -> None:
    shared.clear()
    shared.update(state)


def pool(workers: int, method: str | None = None):
    """A process pool whose workers see ``shared``: fork where the platform has
    it, otherwise spawn. ``method="spawn"`` forces spawn, for parents whose
    threads do not survive fork (e.g. after polars has started its thread pool)."""
    if method != "spawn" and "fork" in mp.get_all_start_methods():
        return mp.get_context("fork").Pool(workers)
    return mp.get_context("spawn").Pool(workers, initializer=_init_worker,
                                        initargs=(dict(shared),))


def pmap(fn: Callable, items: Iterable, workers: int = 1,
         log: Callable[[str], None] | None = None, what: str = "tasks",
         every: int | None = None) -> list:
    """``[fn(x) for x in items]``, in ``workers`` processes when ``workers > 1``
    (results in completion order then, not input order). ``fn`` must be a
    module-level function. Logs ``what: j/n`` every ``every`` results (default:
    ten times in all)."""
    items = list(items)
    every = every or max(1, len(items) // 10)
    out = []

    def done(r) -> None:
        out.append(r)
        if log is not None and len(out) % every == 0:
            log(f"    {what}: {len(out)}/{len(items)}")

    if workers > 1 and len(items) > 1:
        with pool(workers) as p:
            for r in p.imap_unordered(fn, items):
                done(r)
    else:
        for it in items:
            done(fn(it))
    return out
