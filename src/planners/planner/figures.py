"""Figures for the planner's results (matplotlib, headless)."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from simulator.engine.environment import Environment  # noqa: E402
from simulator.utils.maps import map_extent  # noqa: E402
from .scenario import ResolvedScenario  # noqa: E402
from .weather import LEVELS  # noqa: E402

DAMAGE_LABELS = ("d = 0", "d = 0.25", "d = 0.5", "d = 0.75")


def _grid(rs: ResolvedScenario, values: np.ndarray) -> np.ndarray:
    g = np.full(rs.water.shape, np.nan)
    g[rs.cells[:, 0], rs.cells[:, 1]] = values
    return g



def _decorate(ax, env: Environment, rs: ResolvedScenario, checkpoints: bool = True) -> None:
    ext = map_extent(env.half_extent_km)
    ax.imshow(np.where(env.land, 1.0, np.nan), origin="lower", extent=ext, cmap="Greys",
              vmin=0, vmax=1.6, interpolation="nearest")
    iy, ix = rs.base_cell
    ax.plot(env.x_km[ix], env.y_km[iy], marker="s", color="black", ms=6, mec="white")
    if checkpoints:
        for i, cp in enumerate(rs.scenario.checkpoints, 1):
            ax.plot(cp.x_km, cp.y_km, marker="o", color="crimson", ms=5, mec="white")
            ax.annotate(str(i), (cp.x_km, cp.y_km), xytext=(3, 3), textcoords="offset points",
                        fontsize=7, color="crimson")
    ax.set_xticks([])
    ax.set_yticks([])


def _credit(fig, env: Environment) -> None:
    fig.text(0.99, 0.005, env.attribution, ha="right", va="bottom", fontsize=6, color="0.4")


def value_maps(env: Environment, rs: ResolvedScenario, V_ret0: np.ndarray, p: float,
               path: Path) -> None:
    """V_ret*(t = 0) for every weather level (rows) and damage level (columns),
    with the recoverable region R_p outlined."""
    fig, axes = plt.subplots(3, 4, figsize=(11, 8.4), constrained_layout=True)
    ext = map_extent(env.half_extent_km)
    for w in range(3):
        for d in range(4):
            ax = axes[w, d]
            g = _grid(rs, V_ret0[w, d])
            im = ax.imshow(g, origin="lower", extent=ext, vmin=0, vmax=1, cmap="viridis",
                           interpolation="nearest")
            ax.contour(np.nan_to_num(g, nan=0.0) >= p, levels=[0.5], origin="lower", extent=ext,
                       colors="white", linewidths=1.0)
            _decorate(ax, env, rs, checkpoints=False)
            if w == 0:
                ax.set_title(DAMAGE_LABELS[d], fontsize=9)
            if d == 0:
                ax.set_ylabel(LEVELS[w], fontsize=9)
    fig.colorbar(im, ax=axes, shrink=0.6, label="best return probability V_ret (t = 0)")
    fig.suptitle(f"Return values; white line: recoverable region R_p (p = {p})", fontsize=10)
    _credit(fig, env)
    fig.savefig(path, dpi=130)
    plt.close(fig)


def region_compare(env: Environment, rs: ResolvedScenario, Rp: np.ndarray, AS: np.ndarray,
                   p: float, path: Path) -> None:
    """R_p against the almost-sure region (damage 0, each weather level)."""
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.6), constrained_layout=True)
    ext = map_extent(env.half_extent_km)
    for w in range(3):
        code = Rp[w, 0].astype(int) + 2 * AS[w, 0].astype(int)
        g = _grid(rs, code.astype(float))
        cmap = matplotlib.colors.ListedColormap(["#d9d9d9", "#6baed6", "#fd8d3c", "#08519c"])
        axes[w].imshow(g, origin="lower", extent=ext, cmap=cmap, vmin=-0.5, vmax=3.5,
                       interpolation="nearest")
        _decorate(axes[w], env, rs, checkpoints=False)
        axes[w].set_title(f"{LEVELS[w]}, d = 0", fontsize=9)
    handles = [matplotlib.patches.Patch(color=c, label=lab) for c, lab in
               zip(["#d9d9d9", "#6baed6", "#fd8d3c", "#08519c"],
                   ["neither", f"R_p only (p = {p})", "almost-sure only", "both"])]
    fig.legend(handles=handles, loc="lower center", ncol=4, fontsize=8, bbox_to_anchor=(0.5, -0.08))
    fig.suptitle("Recoverable region R_p (main model) vs almost-sure return region (lambda_0 = 0)",
                 fontsize=10)
    _credit(fig, env)
    fig.savefig(path, dpi=130, bbox_inches="tight")
    plt.close(fig)


def tradeoff(curve: list[tuple[float, float, float]], path: Path) -> None:
    """Pr(mission) against p, per departure level: rows of (p, w0, Pr mis)."""
    fig, ax = plt.subplots(figsize=(5, 3.4), constrained_layout=True)
    arr = np.array(curve, dtype=float)
    for w in range(3):
        m = arr[:, 1] == w
        if m.any():
            ax.plot(arr[m, 0], arr[m, 2], marker="o", ms=3, label=f"departure: {LEVELS[w]}")
    ax.set_xlabel("return threshold p")
    ax.set_ylabel("Pr(mission success)")
    ax.set_ylim(0, 1)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    ax.set_title("Mission success under the return constraint", fontsize=10)
    fig.savefig(path, dpi=130)
    plt.close(fig)


def policy_map(env: Environment, rs: ResolvedScenario, policy: np.ndarray, headings: np.ndarray,
               t: int, k: int, path: Path, title: str = "") -> None:
    """Arrows for the action in every cell at step t, automaton state k, for
    each weather level (rows) at damage 0 and 0.5 (columns)."""
    K = len(headings)
    fig, axes = plt.subplots(3, 2, figsize=(7.2, 10), constrained_layout=True)
    xs = env.x_km[rs.cells[:, 1]]
    ys = env.y_km[rs.cells[:, 0]]
    for w in range(3):
        for j, d in enumerate((0, 2)):
            ax = axes[w, j]
            _decorate(ax, env, rs)
            a = policy[t, k, w, d]
            mv = a < K
            r = np.radians(headings[np.minimum(a, K - 1)])
            ax.quiver(xs[mv], ys[mv], np.sin(r[mv]), np.cos(r[mv]), angles="xy", scale=28,
                      width=0.004, color="tab:blue")
            ax.scatter(xs[a == K], ys[a == K], s=8, marker="x", color="tab:orange", label="wait")
            ax.scatter(xs[a == K + 1], ys[a == K + 1], s=18, marker="D", color="black", label="dock")
            ax.set_title(f"{LEVELS[w]}, {DAMAGE_LABELS[d]}", fontsize=9)
            h = env.half_extent_km
            ax.set_xlim(-h, h)
            ax.set_ylim(-h, h)
    axes[0, 0].legend(fontsize=7, loc="lower right")
    fig.suptitle(title or f"Policy at step {t}, automaton state {k}", fontsize=10)
    _credit(fig, env)
    fig.savefig(path, dpi=130)
    plt.close(fig)


def tracks(env: Environment, rs: ResolvedScenario, results: list, path: Path, title: str) -> None:
    """Example tracks of several controllers on the same weather."""
    fig, ax = plt.subplots(figsize=(5.6, 5.6), constrained_layout=True)
    ext = map_extent(env.half_extent_km)
    ax.imshow(np.hypot(env.current_u[0], env.current_v[0]), origin="lower", extent=ext,
              cmap="Blues", alpha=0.5, interpolation="nearest")
    _decorate(ax, env, rs)
    for r, col in zip(results, ["tab:green", "tab:purple", "tab:red"]):
        if r.track is not None and len(r.track):
            ax.plot(r.track[:, 1], r.track[:, 2], color=col, lw=1.2,
                    label=f"{r.controller}: {r.outcome}{', mission' if r.mission else ''}")
    h = env.half_extent_km
    ax.set_xlim(-h, h)
    ax.set_ylim(-h, h)
    ax.legend(fontsize=7, loc="lower right")
    ax.set_title(title, fontsize=9)
    _credit(fig, env)
    fig.savefig(path, dpi=130)
    plt.close(fig)
