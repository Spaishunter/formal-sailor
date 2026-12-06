"""The figures drawn on a map: the route page of each map (paths, wind and current, the
weather series with the plans' value maps) and an empty map axis for your own figures."""

from __future__ import annotations

import math

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import polars as pl

from ...engine.saildrone import SaildroneHull
from ...mapgen.synthetic import is_synthetic
from ...utils.maps import map_extent
from ...utils.plotting import credit, draw_land, draw_marks, index_grid
from ...utils.timeutil import minute_str
from ..agents import POLICY
from ...viewer.planrecords import SERIES_N, read_side, series_hours
from .base import RANKS, loads


class MapViewsMixin:
    """Map figures (``Report``)."""

    def hazard(self, map_id: str) -> np.ndarray:
        """Damage events per hour [t, y, x] for the Saildrone, from gusts and waves
        (the beam-sea term, which depends on the heading, left out)."""
        env = self.env(map_id)
        return SaildroneHull.hazard_grid(env.wind_gusts, env.wave_height)

    def planned_states(self, map_id: str) -> tuple[np.ndarray, dict] | None:
        """Where the evaluated policy's plans expected the drone on the reference mission:
        ``[y, x]`` the highest probability, over all replans and window steps, that a plan
        put the drone in the cell (NaN where no plan did), and the episode. None when the
        policy recorded no plans (a planner without window plans, or older rollouts)."""
        ref = self.reference_mission(map_id)
        ep = next((e for e in self._eps(map_id, POLICY) if ref and (e["start"], e["seed"]) == ref), None)
        if ep is None:
            return None
        df = read_side(self.folder.side_file(ep["traj"], "states"), "states")
        if df is None:
            return None
        env = self.env(map_id)
        g = df.group_by(["iy", "ix"]).agg(pl.col("p").max())
        return index_grid(env.land.shape, g["iy"].to_numpy(), g["ix"].to_numpy(), g["p"].to_numpy()), ep

    def best_path(self, map_id: str, start: str | None) -> np.ndarray | None:
        """The expected best path of a departure ([n, 2] km, ``bestpaths.json``), or None."""
        xy = self.bestpaths.get(map_id, {}).get(start or "", {}).get("xy")
        return np.array(xy, float) if xy else None

    @staticmethod
    def _marks(ax, ep: dict, ms: float = 11, numbers: bool = True) -> None:
        """The base and the checkpoints of an episode (``utils.plotting.draw_marks``)."""
        draw_marks(ax, loads(ep["checkpoints"]), loads(ep["base"]), ms=ms, numbers=numbers)

    def _frame(self, ax, map_id: str, title: str, small: bool = False) -> None:
        env = self.env(map_id)
        draw_land(ax, env)
        h = env.half_extent_km
        ax.set(xlim=(-h, h), ylim=(-h, h), aspect="equal")
        ax.set_title(title, fontsize=6.5 if small else 8, loc="left", pad=3)
        ax.tick_params(labelsize=5 if small else 6)
        eps = self._eps(map_id)
        if eps:
            self._marks(ax, eps[0], 7 if small else 11)

    def _path(self, ax, e: dict, color: str, lw: float, ls: str = "-", alpha: float = 0.9, z: float = 3) -> None:
        t = self._traj(e["traj"])
        ax.plot(t["x_km"].to_numpy(), t["y_km"].to_numpy(), color=color, ls=ls, lw=lw, alpha=alpha, zorder=z)
        ax.plot(t["x_km"][-1], t["y_km"][-1], "x" if e["outcome"] == "lost" else ".", color=color, ms=6, zorder=z + 1)

    def route_plot(self, map_id: str):
        """Every figure of a map on one page. Top row, small: (a) the evaluated policy and the
        5 best other agents on the reference mission (``mission_top``), with the expected best
        path; (b) the policy's top 5 episodes; (c) all its episodes, only when it has more than
        one on the map (not with ``--preset dev``); the legend. Below, the weather series of
        that mission (``weather_series``): ``SERIES_N`` moments in rows of four, the hazard with
        the plan's value map under it, each with the path sailed until then."""
        n = SERIES_N
        mine = self._eps(map_id, POLICY)
        with_c = len(mine) > 1
        cols = 4
        series_rows = 2 * math.ceil(n / cols)
        # drawn for a page of its own with 0.7 cm margins (report.py): 7.7 in wide
        fig = plt.figure(figsize=(7.7, 2.75 + 1.85 * series_rows))
        outer = fig.add_gridspec(2, 1, height_ratios=[2.75, 1.85 * series_rows], hspace=0.08)
        top = outer[0].subgridspec(1, 4 if with_c else 3, wspace=0.18)
        a, b = fig.add_subplot(top[0]), fig.add_subplot(top[1])
        c = fig.add_subplot(top[2]) if with_c else None
        key = fig.add_subplot(top[3] if with_c else top[2])
        self._frame(a, map_id, "(a) Policy + 5 best others", small=True)
        shown = self.mission_top(map_id)
        for e in reversed(shown):
            ag = e["agent"]
            self._path(a, e, self.colors[ag], 1.4 if ag == POLICY else 0.9, self.styles[ag], z=4 if ag == POLICY else 3)
        ref = self.reference_mission(map_id)
        best = self.best_path(map_id, ref[0] if ref else None)
        if best is not None:
            a.plot(best[:, 0], best[:, 1], color="black", ls=(0, (4, 2)), lw=1.0, zorder=6)
        wind = self.wind_field(map_id)
        if wind is not None:
            self._field(a, map_id, "wind", *wind)
        self._frame(b, map_id, "(b) Top 5 of the policy", small=True)
        self._field(b, map_id, "current", *self.current_field(map_id))     # always: white = no current
        top5 = self.top_episodes(map_id)
        for i, e in reversed(list(enumerate(top5))):
            self._path(b, e, RANKS[i], 1.2, z=4 + (5 - i) / 10)
        if c is not None:
            self._frame(c, map_id, "(c) All its episodes", small=True)
            for e in mine:
                self._path(c, e, self.colors[POLICY], 0.7, alpha=0.45)
        hs = [plt.Line2D([], [], color=self.colors[e["agent"]], ls=self.styles[e["agent"]], lw=1.6,
                         label=f"{self.label(e['agent'])}: {e['outcome']}"
                         + (f", {e['hours']:.0f} h" if e["outcome"] == "success" else "")) for e in shown]
        hs += [plt.Line2D([], [], color=RANKS[i], lw=1.6, label=f"(b) {i + 1}. {e['outcome']}, {e['hours']:.0f} h"
                          + f" ({(e['start'] or '')[:10]} s{e['seed']})") for i, e in enumerate(top5)]
        hs += [plt.Line2D([], [], color="black", marker="s", ls="", ms=4, label="base"),
               plt.Line2D([], [], color="black", marker="x", ls="", ms=4, label="lost")]
        if best is not None:
            hs.append(plt.Line2D([], [], color="black", ls=(0, (4, 2)), lw=1.0, label="expected best path (a)"))
        key.axis("off")
        key.legend(handles=hs, loc="center left", ncol=1, fontsize=5, frameon=False,
                   handlelength=1.8, borderaxespad=0)
        grid = outer[1].subgridspec(series_rows, cols + 2, width_ratios=[1] * cols + [0.03, 0.04], wspace=0, hspace=0)
        axes = np.array([[fig.add_subplot(grid[r, k]) for k in range(cols)] for r in range(series_rows)])
        self._series(fig, axes, [fig.add_subplot(grid[r, cols + 1]) for r in range(series_rows)], map_id)
        lines = credit(fig, self.env(map_id), width=190, fontsize=5)
        fig.subplots_adjust(left=0.04, right=0.95, top=0.985, bottom=0.012 + 0.008 * lines)
        return self._bold(fig)

    def static_fields(self, map_id: str, tol: dict | None = None) -> dict:
        """The wind and current fields that do not change while the reference mission is at
        sea (synthetic maps), as {"wind" / "current": (u, v) [y, x] m/s, the direction they
        move towards}; a field that is calm everywhere is left out."""
        tol = tol or {"wind": 0.05, "current": 0.02}
        lo, hi = self._mission_span(map_id)
        out = {}
        for name in ("wind", "current"):
            u, v = self._motion(map_id, name, slice(lo, hi + 1))
            if np.hypot(u[0], v[0]).max() < tol[name]:
                continue
            if np.abs(u - u[:1]).max() <= tol[name] and np.abs(v - v[:1]).max() <= tol[name]:
                out[name] = (u[0], v[0])
        return out

    def _motion(self, map_id: str, name: str, when) -> tuple[np.ndarray, np.ndarray]:
        """The ``wind`` or ``current`` of a map at the time index or slice ``when``, as (u, v)
        m/s in the direction it moves (the wind's "from" components turned round); NaN as 0."""
        env = self.env(map_id)
        u, v = (-env.wind_from_e, -env.wind_from_n) if name == "wind" else (env.current_u, env.current_v)
        return np.nan_to_num(u[when]), np.nan_to_num(v[when])

    def _mission_span(self, map_id: str) -> tuple[int, int]:
        """Time indices of the map from the reference mission's departure to its end."""
        ref = self.reference_mission(map_id)
        ep = None if ref is None else self.episode(POLICY, map_id, *ref)
        env = self.env(map_id)
        if ep is None or not ep.get("departure"):
            return 0, env.t_s.size - 1
        dep = env.seconds_since_start(np.datetime64(ep["departure"]))
        return env.time_index(dep), env.time_index(dep + float(ep["hours"] or 0.0) * 3600.0)

    def wind_field(self, map_id: str) -> tuple[tuple, str] | None:
        """The wind drawn under view (a): ((u, v) [y, x] m/s, the direction it blows to;
        the label) — the steady field, or on a synthetic map whose wind changes during the
        mission the field at departure (it shows the obstacle the map is built around);
        None on a real map whose wind changes (Melissa)."""
        steady = self.static_fields(map_id).get("wind")
        if steady is not None:
            return steady, "steady wind"
        if not is_synthetic(self.env(map_id)):
            return None
        return self._motion(map_id, "wind", self._mission_span(map_id)[0]), "wind at departure (changes)"

    def current_field(self, map_id: str) -> tuple[tuple, str]:
        """The current drawn under view (b): ((u, v) [y, x] m/s, the label) — the steady field,
        zeros with "no current", or, if it changes during the mission, the field at departure."""
        steady = self.static_fields(map_id).get("current")
        if steady is not None:
            return steady, "steady current"
        lo, hi = self._mission_span(map_id)
        u, v = self._motion(map_id, "current", lo)
        if np.hypot(*self._motion(map_id, "current", slice(lo, hi + 1))).max() < 0.02:
            return (np.zeros_like(u), np.zeros_like(v)), "no current"
        return (u, v), "current at departure (changes)"

    def _field(self, ax, map_id: str, name: str, uv: tuple, note: str | None = None) -> None:
        """A wind or current field under a path view: its speed shaded, arrows (scaled by speed)
        in the direction it moves, a small colour bar under the panel labelled ``note``
        (default "steady <name>"). A field without any speed stays white."""
        env = self.env(map_id)
        h = env.half_extent_km
        u, v = uv
        speed = np.where(env.land, np.nan, np.hypot(u, v))
        cmap, ink = ("Blues", "#08306b") if name == "wind" else ("Greens", "#00441b")
        calm = not np.nanmax(speed) >= 0.02
        top = 1.0 if calm else float(np.nanmax(speed))
        ax.imshow(speed, origin="lower", extent=map_extent(h), cmap=cmap, vmin=0, vmax=top * 2.2,
                  alpha=0.6, zorder=0.5)
        step = max(1, env.x_km.size // 9)
        sl = (slice(step // 2, None, step), slice(step // 2, None, step))
        X, Y = np.meshgrid(env.x_km, env.y_km)
        ok = ~env.land[sl] & (np.hypot(u[sl], v[sl]) > 0.05 * top)      # no arrows in calm water
        ax.quiver(X[sl][ok], Y[sl][ok], (u[sl] / top)[ok], (v[sl] / top)[ok], color=ink, alpha=0.55,
                  angles="xy", scale_units="width", scale=14, width=0.006, headwidth=3.5, zorder=2)
        cax = ax.inset_axes([0.3, -0.24, 0.4, 0.03])                        # under the axis numbers
        cb = ax.figure.colorbar(plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(0, top * 2.2)),
                                cax=cax, orientation="horizontal")
        cb.solids.set_alpha(0.6)
        cb.set_ticks([0] if calm else [0, top], labels=["0"] if calm else ["0", f"{top:.1f}"])
        cb.ax.tick_params(labelsize=4.5, length=1.5, pad=1)
        cax.text(0.5, 1.25, f"{note or 'steady ' + name} [m/s]", transform=cax.transAxes, ha="center",
                 va="bottom", fontsize=5)

    def weather_series(self, map_id: str):
        """The weather series alone, as its own figure (the bottom of ``route_plot``)."""
        rows = 2 * math.ceil(SERIES_N / 4)
        fig = plt.figure(figsize=(7.7, 1.85 * rows + 0.2))
        grid = fig.add_gridspec(rows, 6, width_ratios=[1, 1, 1, 1, 0.03, 0.04], wspace=0, hspace=0)
        axes = np.array([[fig.add_subplot(grid[r, k]) for k in range(4)] for r in range(rows)])
        self._series(fig, axes, [fig.add_subplot(grid[r, 5]) for r in range(rows)], map_id)
        lines = credit(fig, self.env(map_id), width=170, fontsize=5)
        fig.subplots_adjust(left=0.06, right=0.93, top=0.95, bottom=0.02 + 0.015 * lines)
        return self._bold(fig)

    @staticmethod
    def _corner(ax, text: str) -> None:
        """A label in the top-left corner of a series panel (the panels touch: no titles)."""
        ax.text(0.02, 0.98, text, transform=ax.transAxes, ha="left", va="top", fontsize=6, zorder=9,
                bbox=dict(boxstyle="square,pad=0.15", fc="white", ec="none", alpha=0.85))

    @staticmethod
    def damage_points(tr: pl.DataFrame) -> pl.DataFrame:
        """The rows of a trajectory where the vessel took damage (its damage rose since the
        row before): hours, x_km, y_km, damage."""
        if "damage" not in tr.columns or tr.height < 2:
            return tr.clear().select([c for c in ("hours", "x_km", "y_km", "damage") if c in tr.columns])
        d = tr["damage"].fill_null(0.0).to_numpy()
        rose = np.r_[d[0] > 0, np.diff(d) > 1e-9]
        return tr.filter(pl.Series(rose)).select("hours", "x_km", "y_km", "damage")

    def _series(self, fig, axes: np.ndarray, caxes: list, map_id: str) -> None:
        """Draw the series into ``axes`` [2 * rows, 4]: the hazard of moment i (``SERIES_N``
        moments, ``viewer.planrecords.series_hours``) in row 2 * (i // 4), the value map of the plan in
        force under it (the rows of moment i, ``value_maps``); a colour bar per row in ``caxes``."""
        ref = self.reference_mission(map_id)
        ep = None if ref is None else self.episode(POLICY, map_id, *ref)
        env = self.env(map_id)
        h = env.half_extent_km
        extent = map_extent(h)
        for ax in axes.flat:
            ax.set(xticks=[], yticks=[])
        if ep is None or ep.get("status") != "ok":
            for ax in [*axes.flat, *caxes]:
                ax.axis("off")
            axes[0, 0].text(0, 0.5, "no episode of the policy on this map", fontsize=7, transform=axes[0, 0].transAxes)
            return
        tr = self._traj(ep["traj"], ("hours", "x_km", "y_km"))
        when = series_hours(float(ep["hours"] or tr["hours"][-1]))
        dep = env.seconds_since_start(np.datetime64(ep["departure"]))
        haz = self.hazard(map_id)
        tis = [env.time_index(dep + t * 3600.0) for t in when]
        hmax = max(float(np.nanmax(np.where(env.land, np.nan, haz[tis]))), 0.5)
        vals = self.value_maps(POLICY, map_id, *ref)
        has_vals = vals is not None and vals.height > 0
        # J is coloured by 1 - J on a log scale: with the default time discount (0.995 per
        # 3 h step) the progress towards the checkpoint is a few percent just below 1, which
        # a linear scale that also has to show the risky cells squeezes into one colour
        miss = np.clip(1.0 - vals["value"].to_numpy(), 1e-4, 1.0) if has_vals else np.array([1e-3, 1.0])
        vnorm = matplotlib.colors.LogNorm(vmin=float(miss.min()), vmax=max(float(miss.max()), 10 * float(miss.min())))
        used = set()
        for i, (t, ti) in enumerate(zip(when, tis)):
            r, k = 2 * (i // 4), i % 4
            top, bot = axes[r, k], axes[r + 1, k]
            used |= {(r, k), (r + 1, k)}
            top.imshow(np.where(env.land, np.nan, haz[ti]), origin="lower", extent=extent, cmap="Oranges",
                       vmin=0, vmax=hmax, zorder=1)
            self._corner(top, f"+{t:.0f} h  {minute_str(env.times[ti])[5:]}")
            v = vals.filter(pl.col("moment") == i) if has_vals else None
            if v is not None and v.height:
                s_h = float(v["hours"][0])
                grid = index_grid(env.land.shape, v["iy"].to_numpy(), v["ix"].to_numpy(), v["value"].to_numpy())
                bot.imshow(np.where(env.land, np.nan, np.clip(1.0 - grid, 1e-4, 1.0)), origin="lower",
                           extent=extent, cmap="viridis_r", norm=vnorm, zorder=1)
                self._corner(bot, f"plan value at +{s_h:.0f} h")
            else:
                bot.text(0.5, 0.5, "no value map\nrecorded", transform=bot.transAxes, ha="center", va="center",
                         fontsize=6, color="0.3")
            seg = tr.filter(pl.col("hours") <= t + 1e-9)
            for ax in (top, bot):
                draw_land(ax, env, vmax=1.6, zorder=2)
                self._marks(ax, ep, ms=4, numbers=False)
                if seg.height:
                    ax.plot(seg["x_km"].to_numpy(), seg["y_km"].to_numpy(), color="crimson", lw=1.0, zorder=6)
                    ax.plot(seg["x_km"][-1], seg["y_km"][-1], "o", ms=3, color="crimson", zorder=7)
                    hit = self.damage_points(seg)
                    if hit.height:
                        ax.plot(hit["x_km"].to_numpy(), hit["y_km"].to_numpy(), "X", ms=5, mfc="gold",
                                mec="black", mew=0.6, zorder=8)
                ax.set(xlim=(-h, h), ylim=(-h, h), aspect="equal")
        for (r, k), ax in np.ndenumerate(axes):
            if (r, k) not in used:
                ax.axis("off")
        for r, cax in enumerate(caxes):
            if not any((r, k) in used for k in range(axes.shape[1])):
                cax.axis("off")
                continue
            if r % 2 == 0:
                cb = fig.colorbar(plt.cm.ScalarMappable(cmap="Oranges", norm=plt.Normalize(0.0, hmax)), cax=cax)
                cb.set_label("damage / h", fontsize=5.5, labelpad=2)
            else:                       # ticks in J: 1 - J = 1, 0.1, 0.01, ... -> 0, 0.9, 0.99, ...
                cb = fig.colorbar(plt.cm.ScalarMappable(cmap="viridis_r", norm=vnorm), cax=cax)
                ticks = [10.0 ** -e for e in range(5) if vnorm.vmin <= 10.0 ** -e <= vnorm.vmax]
                cb.set_ticks(ticks, labels=[f"{1 - m:.{e}f}" if e else "0" for e, m in
                                            ((round(-np.log10(m)), m) for m in ticks)])
                cb.ax.minorticks_off()
                cb.set_label("plan value J (log of 1 - J)", fontsize=5.5, labelpad=2)
            cb.ax.tick_params(labelsize=5)

    def map_axes(self, map_id: str, ax=None, title: str = ""):
        """An axis with the map drawn: land, the extent, base and numbered checkpoints. Add
        the map credit below the figure with ``credit(fig, rep.env(map_id))``
        (``simulator.utils.plotting``)."""
        if ax is None:
            _, ax = plt.subplots(figsize=(4.0, 4.0))
        self._frame(ax, map_id, title)
        return ax
