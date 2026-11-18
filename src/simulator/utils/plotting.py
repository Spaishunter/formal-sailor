"""The map background shared by the planners' result figures (``planner.figures``,
``rhplan.figures``). Arguments are duck-typed: ``env`` is an
``engine.environment.Environment``, ``rs`` a ``planner.scenario.ResolvedScenario``.
Every figure must carry the map's attribution (``credit``).
"""

from __future__ import annotations

import numpy as np

from .maps import map_extent


def cell_grid(rs, values: np.ndarray) -> np.ndarray:
    """Values per MDP cell (``rs.cells`` order) as a [y, x] image, NaN elsewhere."""
    g = np.full(rs.water.shape, np.nan)
    g[rs.cells[:, 0], rs.cells[:, 1]] = values
    return g


def draw_land(ax, env, vmax: float = 1.5, **kw) -> None:
    """Land cells in grey, water transparent."""
    ax.imshow(np.where(env.land, 1.0, np.nan), origin="lower", extent=map_extent(env.half_extent_km),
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


def credit(fig, env, left: bool = False) -> None:
    """The map's data attribution in small grey text at the bottom of the figure."""
    if left:
        fig.text(0.01, 0.005, env.attribution, fontsize=6, color="0.4")
    else:
        fig.text(0.99, 0.005, env.attribution, ha="right", va="bottom", fontsize=6, color="0.4")
