"""Figures of the receding-horizon planner (matplotlib, Agg). Every figure
carries the map's attribution (Open-Meteo data is CC BY 4.0)."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from simulator.engine.environment import Environment  # noqa: E402
from simulator.utils.maps import map_extent  # noqa: E402
from simulator.utils.plotting import action_arrows, cell_grid, credit, draw_land, save_figure  # noqa: E402
from simulator.utils.timeutil import minute_str  # noqa: E402
from ..planner.scenario import ResolvedScenario  # noqa: E402


def _decorate(ax, env: Environment, rs: ResolvedScenario, sc=None):
    draw_land(ax, env, vmax=1.5)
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
    credit(fig, env, left=True)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    save_figure(fig, path)


def value_maps(path, env, rs, V0: np.ndarray, delta: float, issue) -> None:
    """V_safe at t = 0 per damage level, with the contour 1 - delta."""
    D = V0.shape[0]
    fig, axes = plt.subplots(1, D, figsize=(3.6 * D, 3.6), squeeze=False)
    for d, ax in enumerate(axes[0]):
        g = cell_grid(rs, V0[d])
        im = ax.imshow(g, origin="lower", extent=map_extent(env.half_extent_km, env.half_extent_y_km), vmin=max(0.0, 1 - 4 * delta),
                       vmax=1.0, cmap="viridis")
        if np.nanmin(g) < 1 - delta < np.nanmax(g):
            ax.contour(env.x_km, env.y_km, np.nan_to_num(g, nan=1.0), levels=[1 - delta],
                       colors="w", linewidths=1)
        _decorate(ax, env, rs)
        ax.set_title(f"V_safe, damage level {d}", fontsize=9)
    fig.colorbar(im, ax=axes[0].tolist(), shrink=0.8)
    fig.suptitle(f"Safety values at issue {minute_str(issue)} (white: 1 − δ)", fontsize=10)
    save_figure(fig, path, env, left=True)


def regions(path, env, rs, R0: np.ndarray, AS0: np.ndarray, issue) -> None:
    """R_delta and the almost-sure safe region (lambda_0 = 0) per damage level:
    0 neither, 1 R_delta only, 2 both, 3 almost-sure only."""
    D = R0.shape[0]
    fig, axes = plt.subplots(1, D, figsize=(3.6 * D, 3.6), squeeze=False)
    cmap = matplotlib.colors.ListedColormap(["tab:red", "gold", "tab:green", "tab:blue"])
    for d, ax in enumerate(axes[0]):
        code = np.where(R0[d] & AS0[d], 2, np.where(R0[d], 1, np.where(AS0[d], 3, 0)))
        ax.imshow(cell_grid(rs, code), origin="lower", extent=map_extent(env.half_extent_km, env.half_extent_y_km), cmap=cmap,
                  vmin=-0.5, vmax=3.5)
        _decorate(ax, env, rs)
        ax.set_title(f"damage level {d}", fontsize=9)
    handles = [matplotlib.patches.Patch(color=cmap(i), label=lb) for i, lb in
               enumerate(["neither", "R_δ only", "R_δ and almost-sure", "almost-sure only"])]
    fig.legend(handles=handles, loc="lower right", fontsize=7, ncol=4)
    fig.suptitle(f"Risk-bounded region R_δ vs almost-sure safe region, {minute_str(issue)}",
                 fontsize=10)
    _save(fig, path, env)


def policy(path, env, rs, sc, plan, prog, issue) -> None:
    """The first step's action per cell for k = 0 (and the next automaton
    states), damage 0: arrows for headings, dots for wait, red where the
    monitor (pi_safe) decides."""
    nk = min(prog.n_cp, 3)
    fig, axes = plt.subplots(1, nk, figsize=(4.2 * nk, 4.2), squeeze=False)
    x = env.x_km[rs.cells[:, 1]]
    y = env.y_km[rs.cells[:, 0]]
    for k, ax in enumerate(axes[0]):
        if plan.follows_safe or plan.policy is None:
            a = plan.pi_safe[0, 0]
        else:
            a = plan.policy[0, k, 0]
        forced = plan.V_safe[0, 0] < 1 - plan.delta
        col = np.where(forced, "tab:red", "tab:blue")
        mv = action_arrows(ax, x, y, a, sc.headings_deg, color=col, scale=25, width=0.004)
        ax.plot(x[~mv], y[~mv], ".", color="0.3", ms=3)
        _decorate(ax, env, rs)
        ax.set_title(f"next checkpoint {k + 1}", fontsize=9)
    fig.suptitle(f"Policy at the first step, damage 0, {minute_str(issue)} (red: monitor)",
                 fontsize=10)
    _save(fig, path, env)


def tracks(path, env, rs, sc, tracks: dict, start: str) -> None:
    fig, ax = plt.subplots(figsize=(5.5, 5.5))
    g = env.wind_gusts[env.time_index(env.seconds_since_start(np.datetime64(start)))]
    ax.imshow(g, origin="lower", extent=map_extent(env.half_extent_km, env.half_extent_y_km), cmap="Greys", alpha=0.35)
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
    save_figure(fig, path)


def pareto(path, points: list[dict], delta: float | None = None, title: str = "Pareto front") -> None:
    """2-panel Pareto front: Pr(lost) vs J / Pr(mission), and Pr(lost) vs expected active hours."""
    front = [p for p in points if not p["dominated"]]
    dom = [p for p in points if p["dominated"]]
    fig, ax = plt.subplots(1, 2, figsize=(9.2, 3.8))
    if dom:
        ax[0].scatter([p["pr_lost"] for p in dom], [p["value"] for p in dom], c="0.75", s=20, alpha=0.6, label="dominated")
        ax[1].scatter([p["pr_lost"] for p in dom], [p["expected_hours"] for p in dom], c="0.75", s=20, alpha=0.6, label="dominated")
    max_fl = max((p["pr_lost"] for p in front), default=0.0)
    if front:
        fl = [p["pr_lost"] for p in front]
        fv = [p["value"] for p in front]
        fh = [p["expected_hours"] for p in front]
        ax[0].plot(fl, fv, "o-", color="tab:blue", ms=4.5, label="Pareto J")
        ax[0].plot(fl, [p["pr_mis"] for p in front], "s--", color="tab:green", ms=4, alpha=0.85, label="Pr(mission)")
        if max(fv) - min(fv) > 1e-4:
            sc = ax[1].scatter(fl, fh, c=fv, cmap="viridis", s=38, edgecolors="k", linewidths=0.5, zorder=3, label="Pareto front")
            fig.colorbar(sc, ax=ax[1], label="J", shrink=0.85)
        else:
            ax[1].plot(fl, fh, "o", color="tab:blue", ms=5, zorder=3, label="Pareto front")
        ax[1].plot(fl, fh, "-", color="tab:blue", lw=1.0, alpha=0.6, zorder=2)
    note = ""
    if delta is not None:
        if max_fl >= 0.35 * delta:
            for a in ax:
                a.axvline(delta, color="tab:red", ls=":", lw=1.2, label=f"δ = {delta:g}")
        else:
            note = f" (all points ≪ δ = {delta:g})"
    ax[0].set(xlabel="Pr(lost)", ylabel="J / Pr(mission)", title="Safety vs mission objective")
    ax[1].set(xlabel="Pr(lost)", ylabel="expected hours to goal", title="Safety vs expected time")
    for a in ax:
        a.ticklabel_format(useOffset=False)
        a.legend(fontsize=8)
        a.grid(alpha=0.25)
    fig.suptitle(title + note, fontsize=10)
    fig.tight_layout()
    save_figure(fig, path)
