"""The map background shared by the result figures (``planner.figures``,
``rhplan.figures``, the evaluation report, the viewer, the map previews). Arguments
are duck-typed: ``env`` is an ``engine.environment.Environment`` (or a map dataset
for ``attribution`` and ``credit``), ``rs`` a ``planner.scenario.ResolvedScenario``.
Every figure must carry the map's attribution (``credit``).
"""

from __future__ import annotations

import textwrap

import numpy as np

from .maps import map_extent


def index_grid(shape: tuple, iy, ix, values) -> np.ndarray:
    """A [y, x] image of ``shape`` with ``values`` at the cells (``iy``, ``ix``), NaN elsewhere."""
    g = np.full(shape, np.nan)
    g[np.asarray(iy, int), np.asarray(ix, int)] = values
    return g


def cell_grid(rs, values: np.ndarray) -> np.ndarray:
    """Values per MDP cell (``rs.cells`` order) as a [y, x] image, NaN elsewhere."""
    return index_grid(rs.water.shape, rs.cells[:, 0], rs.cells[:, 1], values)


def draw_marks(ax, checkpoints, base=None, ms: float = 11, numbers: bool = True, z: float = 5) -> None:
    """A mission's marks in km: the checkpoints as white circles of size ``ms`` (numbered
    from 1 with ``numbers``), the base as a black square."""
    for i, (x, y) in enumerate(checkpoints or [], 1):
        ax.plot(x, y, "o", ms=ms, mfc="white", mec="black", mew=max(0.7, ms / 9), zorder=z)
        if numbers:
            ax.text(x, y, str(i), ha="center", va="center", fontsize=0.65 * ms, zorder=z + 1)
    if base:
        ax.plot(*base, "s", ms=0.73 * ms, color="black", zorder=z, label="base")


def draw_land(ax, env, vmax: float = 1.5, **kw) -> None:
    """Land cells in grey, water transparent."""
    ax.imshow(np.where(env.land, 1.0, np.nan), origin="lower", extent=map_extent(env.half_extent_km, env.half_extent_y_km),
              cmap="Greys", vmin=0, vmax=vmax, **kw)


def action_arrows(ax, x: np.ndarray, y: np.ndarray, actions: np.ndarray,
                  headings_deg: np.ndarray, color="tab:blue", **quiver_kw) -> np.ndarray:
    """One arrow per cell for heading actions (``actions < len(headings_deg)``);
    other actions (wait, dock, ...) are left to the caller. ``color`` may be one
    colour or one per cell. Returns the mask of heading actions."""
    K = len(headings_deg)
    mv = actions < K
    r = np.radians(np.asarray(headings_deg)[np.minimum(actions, K - 1)])
    col = color[mv] if isinstance(color, np.ndarray) else color
    ax.quiver(x[mv], y[mv], np.sin(r[mv]), np.cos(r[mv]), color=col, **quiver_kw)
    return mv


def attribution(env) -> str:
    """The data credit a map carries: ``env.attribution`` of an ``Environment``, or the
    ``attribution`` attribute of a map dataset (the text the map builder wrote)."""
    if hasattr(env, "attribution"):
        return str(env.attribution)
    return str(env.attrs.get("attribution", ""))


def credit(fig, env, left: bool = False, width: int | None = None, fontsize: float = 6) -> int:
    """The map's data attribution in small grey text at the bottom of the figure,
    wrapped at ``width`` characters if given; returns the number of lines."""
    text = attribution(env)
    lines = textwrap.wrap(text, width) if width else [text]
    x, ha = (0.01, "left") if left else (0.99, "right")
    fig.text(x, 0.005, "\n".join(lines), ha=ha, va="bottom", fontsize=fontsize, color="0.4")
    return len(lines)


def save_figure(fig, path, env=None, dpi: int = 110, left: bool = False, **savefig_kw) -> None:
    """Save ``fig`` to ``path`` and close it; with ``env``, first add its data credit
    (``credit``, at the bottom ``left`` or right)."""
    import matplotlib.pyplot as plt
    if env is not None:
        credit(fig, env, left=left)
    fig.savefig(path, dpi=dpi, **savefig_kw)
    plt.close(fig)
