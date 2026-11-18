"""Figures of the receding-horizon planner (matplotlib, Agg). Every figure
carries the map's attribution (Open-Meteo data is CC BY 4.0)."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from simulator.engine.environment import Environment  # noqa: E402
from simulator.utils.maps import map_extent  # noqa: E402
from ..planner.scenario import ResolvedScenario  # noqa: E402


def _grid(env: Environment, rs: ResolvedScenario, values: np.ndarray) -> np.ndarray:
    g = np.full(rs.water.shape, np.nan)
    g[rs.cells[:, 0], rs.cells[:, 1]] = values
    return g



def _decorate(ax, env: Environment, rs: ResolvedScenario, sc=None):
    land = np.where(env.land, 1.0, np.nan)
    ax.imshow(land, origin="lower", extent=map_extent(env.half_extent_km), cmap="Greys", vmin=0, vmax=1.5)
    iy, ix = rs.base_cell
    ax.plot(env.x_km[ix], env.y_km[iy], "s", color="k", ms=6, label="base")
    for i, m in enumerate(rs.checkpoint_cells):
        cy, cx = rs.cells[m].T
        ax.plot(env.x_km[cx], env.y_km[cy], "o", mfc="none", mec="tab:red", ms=7)
        ax.annotate(str(i + 1), (env.x_km[cx].mean(), env.y_km[cy].mean()), color="tab:red",
                    ha="center", va="center", fontsize=8, weight="bold")
    ax.set_xlabel("x (km)")
    ax.set_ylabel("y (km)")


def _save(fig, path, env: Environment):
    fig.text(0.01, 0.005, env.attribution, fontsize=6, color="0.4")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, dpi=110)
    plt.close(fig)


def value_maps(path, env, rs, V0: np.ndarray, delta: float, issue) -> None:
    """V_safe at t = 0 per damage level, with the contour 1 - delta."""
    D = V0.shape[0]
    fig, axes = plt.subplots(1, D, figsize=(3.6 * D, 3.6), squeeze=False)
    for d, ax in enumerate(axes[0]):
        g = _grid(env, rs, V0[d])
        im = ax.imshow(g, origin="lower", extent=map_extent(env.half_extent_km), vmin=max(0.0, 1 - 4 * delta),
                       vmax=1.0, cmap="viridis")
        if np.nanmin(g) < 1 - delta < np.nanmax(g):
            ax.contour(env.x_km, env.y_km, np.nan_to_num(g, nan=1.0), levels=[1 - delta],
                       colors="w", linewidths=1)
        _decorate(ax, env, rs)
        ax.set_title(f"V_safe, damage level {d}", fontsize=9)
    fig.colorbar(im, ax=axes[0].tolist(), shrink=0.8)
    fig.suptitle(f"Safety values at issue {str(issue)[:16]} (white: 1 − δ)", fontsize=10)
    fig.text(0.01, 0.005, env.attribution, fontsize=6, color="0.4")
    fig.savefig(path, dpi=110)
    plt.close(fig)


def regions(path, env, rs, R0: np.ndarray, AS0: np.ndarray, issue) -> None:
    """R_delta and the almost-sure safe region (lambda_0 = 0) per damage level:
    0 neither, 1 R_delta only, 2 both, 3 almost-sure only."""
    D = R0.shape[0]
    fig, axes = plt.subplots(1, D, figsize=(3.6 * D, 3.6), squeeze=False)
    cmap = matplotlib.colors.ListedColormap(["tab:red", "gold", "tab:green", "tab:blue"])
    for d, ax in enumerate(axes[0]):
        code = np.where(R0[d] & AS0[d], 2, np.where(R0[d], 1, np.where(AS0[d], 3, 0)))
        ax.imshow(_grid(env, rs, code), origin="lower", extent=map_extent(env.half_extent_km), cmap=cmap,
                  vmin=-0.5, vmax=3.5)
        _decorate(ax, env, rs)
        ax.set_title(f"damage level {d}", fontsize=9)
    handles = [matplotlib.patches.Patch(color=cmap(i), label=lb) for i, lb in
               enumerate(["neither", "R_δ only", "R_δ and almost-sure", "almost-sure only"])]
    fig.legend(handles=handles, loc="lower right", fontsize=7, ncol=4)
    fig.suptitle(f"Risk-bounded region R_δ vs almost-sure safe region, {str(issue)[:16]}",
                 fontsize=10)
    _save(fig, path, env)


def policy(path, env, rs, sc, plan, prog, issue) -> None:
    """The first step's action per cell for k = 0 (and the next automaton
    states), damage 0: arrows for headings, dots for wait, red where the
    monitor (pi_safe) decides."""
    nk = min(prog.n_cp, 3)
    fig, axes = plt.subplots(1, nk, figsize=(4.2 * nk, 4.2), squeeze=False)
    K = sc.n_headings
    x = env.x_km[rs.cells[:, 1]]
    y = env.y_km[rs.cells[:, 0]]
    for k, ax in enumerate(axes[0]):
        if plan.aborted or plan.policy is None:
            a = plan.pi_safe[0, 0]
        else:
            a = plan.policy[0, k, 0]
        forced = plan.V_safe[0, 0] < 1 - plan.delta
        mv = a < K
        h = np.radians(sc.headings_deg[np.minimum(a, K - 1)])
        col = np.where(forced, "tab:red", "tab:blue")
        ax.quiver(x[mv], y[mv], np.sin(h[mv]), np.cos(h[mv]), color=col[mv], scale=25, width=0.004)
        ax.plot(x[~mv], y[~mv], ".", color="0.3", ms=3)
        _decorate(ax, env, rs)
        ax.set_title(f"next checkpoint {k + 1}", fontsize=9)
    fig.suptitle(f"Policy at the first step, damage 0, {str(issue)[:16]} (red: monitor)",
                 fontsize=10)
    _save(fig, path, env)


def tracks(path, env, rs, sc, tracks: dict, start: str) -> None:
    fig, ax = plt.subplots(figsize=(5.5, 5.5))
    g = env.wind_gusts[env.time_index(env.seconds_since_start(np.datetime64(start)))]
    ax.imshow(g, origin="lower", extent=map_extent(env.half_extent_km), cmap="Greys", alpha=0.35)
    for name, tr in tracks.items():
        if tr is not None and len(tr):
            ax.plot(tr[:, 1], tr[:, 2], lw=1.2, label=name)
    _decorate(ax, env, rs)
    ax.legend(fontsize=7)
    ax.set_title(f"Level c tracks, departure {start}", fontsize=10)
    _save(fig, path, env)


def tradeoff(path, trade: list[dict]) -> None:
    d = [t["delta"] for t in trade]
    fig, ax = plt.subplots(1, 2, figsize=(9, 3.6))
    ax[0].plot(d, [t["success"] for t in trade], "o-", label="success")
    ax[0].plot(d, [t["lost"] for t in trade], "s-", label="lost")
    ax[0].plot(d, d, ":", color="0.5", label="δ")
    ax[0].set_xlabel("δ")
    ax[0].legend(fontsize=8)
    ax[1].plot(d, [t["hours_median"] if t["hours_median"] is not None else np.nan for t in trade],
               "o-")
    ax[1].set_xlabel("δ")
    ax[1].set_ylabel("median mission hours (successes)")
    fig.suptitle(f"Trade-off over δ (level {trade[0]['level']})", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)
