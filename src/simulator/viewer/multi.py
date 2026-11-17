"""Several synthesised policies sailing the same mission in one window.

Every policy gets its own ``MissionRunner`` (``planner.execute``) on the same
map, start time and seed; the runners are stepped in lockstep, so the boats
always see the same weather. Keys as in ``Viewer``:

    space   pause / resume          + / -   faster / slower
    m       cycle background field  c       current on / off
    h       damage risk on / off    r       restart all boats
"""

from __future__ import annotations

from collections.abc import Callable

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Polygon, Rectangle

from .app import FIELDS, SPEEDS, Viewer, _free_keys, _rotate

COLOURS = ("#ff7f0e", "#1f77b4", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#17becf", "#bcbd22")


class MultiViewer(Viewer):
    """``policies``: list of (name, make_runner, state_names); ``make_runner()``
    returns a fresh ``MissionRunner`` (also used by restart)."""

    def __init__(self, policies: list[tuple[str, Callable, list[str]]], field: str = "wind",
                 speed_index: int = 4):
        if not policies:
            raise ValueError("no policies")
        self.policies = policies
        self.runners = [make() for _, make, _ in policies]
        # attributes the inherited field helpers use
        self.runner = None
        self.restart = None
        self.label = ""
        self.sim = self.runners[0].sim
        self.env = self.sim.env
        self.field = field
        self.speed_index = speed_index
        self.paused = False
        self.zoomed = False
        self.restarts = 0
        self._shown_ti, self._shown_field, self._shown_key = -1, "", None
        self._before_current = "wind" if field == "current" else field
        self._before_risk = "wind" if field == "risk" else field
        self._risk_ti = -1
        self.key_buttons = {}
        _free_keys({" ", "+", "=", "-", "m", "c", "h", "r"})
        self._build_figure()
        self.update(0)

    @property
    def fields(self) -> tuple[str, ...]:
        return FIELDS

    # --- layout ------------------------------------------------------------------
    def _build_figure(self) -> None:
        self.fig = plt.figure(figsize=(15, 8.5))
        gs = self.fig.add_gridspec(1, 2, width_ratios=(1.55, 1), left=0.05, right=0.99,
                                   top=0.92, bottom=0.06, wspace=0.12)
        self.ax = self.fig.add_subplot(gs[0, 0])
        self.ax_info = self.fig.add_subplot(gs[0, 1])
        self.ax_info.axis("off")
        e, ax = self.env, self.ax
        ax.set_aspect("equal")
        ax.set_xlabel("x (km east of centre)")
        ax.set_ylabel("y (km north of centre)")
        mag, _, _ = self._field_values(0)
        self.mesh = ax.pcolormesh(e.x_km, e.y_km, mag, shading="nearest")
        self.cbar = self.fig.colorbar(self.mesh, ax=ax, fraction=0.04, pad=0.01)
        land = np.ma.masked_where(~e.land, np.ones_like(e.land, float))
        ax.pcolormesh(e.x_km, e.y_km, land, shading="nearest",
                      cmap=ListedColormap(["#b08b5a"]), zorder=2)
        step = max(1, e.x_km.size // 15)
        self._qsl = (slice(None, None, step), slice(None, None, step))
        qx, qy = np.meshgrid(e.x_km[self._qsl[1]], e.y_km[self._qsl[0]])
        self.quiver = ax.quiver(qx, qy, np.zeros_like(qx), np.ones_like(qy),
                                color="white", alpha=0.6, zorder=3, pivot="middle")

        rs = self.runners[0].rs
        h = e.cell_km / 2
        iy, ix = rs.base_cell
        ax.add_patch(Rectangle((e.x_km[ix] - h, e.y_km[iy] - h), 2 * h, 2 * h, fill=False,
                               edgecolor="black", lw=2, zorder=5))
        ax.text(e.x_km[ix], e.y_km[iy] - h, "base", ha="center", va="top", fontsize=8, zorder=5)
        for n, cp in enumerate(rs.scenario.checkpoints):
            for cy, cx in rs.cells[rs.checkpoint_cells[n]]:
                ax.add_patch(Rectangle((e.x_km[cx] - h, e.y_km[cy] - h), 2 * h, 2 * h, lw=1.2,
                                       facecolor="white", edgecolor="black", alpha=0.35, zorder=4))
            ax.text(cp.x_km, cp.y_km, str(n + 1), ha="center", va="center", fontsize=10,
                    weight="bold", color="black", zorder=5)

        self.tracks, self.boats, handles = [], [], []
        for i, (name, _, _) in enumerate(self.policies):
            col = COLOURS[i % len(COLOURS)]
            tr = Line2D([], [], color=col, lw=1.4, alpha=0.9, zorder=6)
            ax.add_line(tr)
            boat = Polygon(np.zeros((4, 2)), closed=True, facecolor=col, edgecolor="black",
                           zorder=7)
            ax.add_patch(boat)
            self.tracks.append(tr)
            self.boats.append(boat)
            handles.append(Line2D([], [], color=col, lw=3, label=name))
        ax.legend(handles=handles, loc="upper left", fontsize=8, framealpha=0.8)

        self.info = self.ax_info.text(0.0, 1.0, "", va="top", ha="left", family="monospace",
                                      fontsize=9, transform=self.ax_info.transAxes)
        # one block per policy: a name in the boat's colour, then its state
        n = len(self.policies)
        dy = min(0.2, 0.82 / n)
        self.block_names, self.block_texts = [], []
        for i, (name, _, _) in enumerate(self.policies):
            y = 0.94 - i * dy
            self.block_names.append(self.ax_info.text(
                0.0, y, f"■ {name}", va="top", ha="left", family="monospace", fontsize=9.5,
                weight="bold", color=COLOURS[i % len(COLOURS)], transform=self.ax_info.transAxes))
            self.block_texts.append(self.ax_info.text(
                0.0, y - 0.025, "", va="top", ha="left", family="monospace", fontsize=9,
                transform=self.ax_info.transAxes))
        self.help = self.ax_info.text(0.0, 0.0, "\n".join(self.help_lines()), va="bottom",
                                      ha="left", family="monospace", fontsize=9,
                                      transform=self.ax_info.transAxes)
        self.title = self.fig.suptitle("", fontsize=12)
        self.fig.text(0.99, 0.01, e.attribution, ha="right", fontsize=8, color="grey")
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)
        try:
            self.fig.canvas.manager.set_window_title("policies: " + ", ".join(
                n for n, _, _ in self.policies))
        except AttributeError:
            pass

    # --- interaction -------------------------------------------------------------
    def _restart(self) -> None:
        self.runners = [make() for _, make, _ in self.policies]
        self.sim = self.runners[0].sim
        self.restarts += 1
        self._shown_ti = -1

    def on_key(self, event) -> None:
        if event.key == "r":
            self._restart()
            self.update(None, advance=False)
            return
        super().on_key(event)

    def help_lines(self) -> list[str]:
        return ["space: pause   +/-: sim speed   r: restart all",
                "m: map field   c: current   h: damage risk"]

    # --- drawing -----------------------------------------------------------------
    def _clock_sim(self):
        """The simulation of a boat still sailing (all running boats share the clock)."""
        for r in self.runners:
            if not r.done:
                return r.sim
        return max((r.sim for r in self.runners), key=lambda s: s.t_s)

    def update(self, _frame, advance: bool = True):
        if advance and not self.paused:
            for r in self.runners:
                for _ in range(SPEEDS[self.speed_index]):
                    if not r.step():
                        break
        clock = self._clock_sim()
        self.sim = clock
        e = self.env
        ti = e.time_index(clock.t_s)
        key = self._field_key(ti)
        if key != self._shown_key or self._shown_ti < 0:
            mag, ue, vn = self._field_values(ti)
            if self.field != self._shown_field:
                vmax, label, cmap = self._field_scale()
                self.mesh.set_cmap(cmap)
                self.mesh.set_clim(0, vmax if np.isfinite(vmax) and vmax > 0 else 1)
                self.cbar.set_label(label)
            self.mesh.set_array(mag)
            arrows = self._arrows()
            if arrows:
                with np.errstate(invalid="ignore", divide="ignore"):
                    norm = np.hypot(ue, vn)
                    ue, vn = ue / norm, vn / norm
                self.quiver.set_UVC(np.nan_to_num(ue[self._qsl]), np.nan_to_num(vn[self._qsl]))
            self.quiver.set_visible(arrows)
            self._shown_ti, self._shown_field, self._shown_key = ti, self.field, key

        half = e.half_extent_km
        self.ax.set_xlim(-half, half)
        self.ax.set_ylim(-half, half)
        size = 2 * half * 0.022
        hull = np.array([(0, 1.0), (-0.45, -0.6), (0, -0.35), (0.45, -0.6)]) * size
        for r, tr, boat in zip(self.runners, self.tracks, self.boats):
            s = r.sim
            pts = np.array([(p.x_km, p.y_km) for p in s.track])
            tr.set_data(pts[:, 0], pts[:, 1])
            boat.set_xy(_rotate(hull, s.vessel.heading_deg) + (s.x_km, s.y_km))
            boat.set_alpha(0.45 if r.done and not r.result.mission else 1.0)

        self.info.set_text(f"mission time {self.runners[0].hours:6.1f} h")
        for txt, block in zip(self.block_texts, self._blocks()):
            txt.set_text(block)
        tstr = np.datetime_as_string(clock.time, unit="m").replace("T", " ")
        state = "PAUSED" if self.paused else ("ALL DONE" if all(r.done for r in self.runners)
                                              else "RUNNING")
        self.title.set_text(f"{len(self.runners)} policies  |  {tstr} UTC  |  {state}  |  "
                            f"x{SPEEDS[self.speed_index] * clock.dt_s / 60:g} min/frame")
        return ()

    def _status(self, r) -> str:
        m = r.mission
        if r.done:
            res = r.result
            if res.mission:
                return "MISSION COMPLETE"
            return f"{res.outcome.upper()}" + (f" ({res.lost_reason})" if res.lost_reason else "")
        if r.k < m.n_cp:
            return f"to checkpoint {r.k + 1}"
        return "returning" if r.k == m.n_cp else "window missed, returning"

    def _blocks(self) -> list[str]:
        """Per policy: its state as a few lines (the name is drawn separately)."""
        out = []
        for (name, _, names), r in zip(self.policies, self.runners):
            m, s, ctl = r.mission, r.sim, r.controller
            st = r.state(False)
            done = min(r.k, m.n_cp) if r.k != m.failed else "-"
            w = getattr(st, "w", None)
            if w is None:          # receding-horizon runner: no weather chain, the day's forecast
                ctx = getattr(r, "ctx", None)
                issue = getattr(ctx, "issue", None)
                wname = ("forecast " + np.datetime_as_string(issue, unit="h")[5:].replace("T", " ")
                         if issue is not None else "-")
            else:
                wname = names[w] if names and w < len(names) else str(w)
            v = getattr(ctl, "v_ret", None)
            out.append("\n".join([
                f"   {self._status(r):<26} checkpoints {done}/{m.n_cp}",
                f"   action {getattr(ctl, 'action', '') or '-':<18}"
                + (f" V_ret {v:5.3f}" if v is not None else "")
                + ("  RETURN" if getattr(ctl, "below", False) else "")
                + ("  ABORTED" if getattr(getattr(ctl, "plan", None), "aborted", False) else ""),
                f"   weather {wname:<22} damage {s.vessel.damage:4.2f}",
                f"   SOG {s.sog_mps:4.2f} m/s   track {self._track_km(s):6.1f} km",
            ]))
        return out

    def _info_text(self) -> str:
        return "\n\n".join(self._blocks())

    @staticmethod
    def _track_km(s) -> float:
        pts = np.array([(p.x_km, p.y_km) for p in s.track])
        return float(np.hypot(*np.diff(pts, axis=0).T).sum()) if len(pts) > 1 else 0.0
