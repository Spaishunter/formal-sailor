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
from matplotlib.lines import Line2D
from matplotlib.patches import Polygon

from ..utils.navigation import track_length_km
from .app import FIELDS, SPEEDS, Viewer, _free_keys, _rotate
from .runner import MissionStatus

COLOURS = ("#ff7f0e", "#1f77b4", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#17becf", "#bcbd22")


class MultiViewer(Viewer):
    """``policies``: list of (name, make_runner); ``make_runner()`` returns a fresh
    mission runner (also used by restart)."""

    def __init__(self, policies: list[tuple[str, Callable]], field: str = "wind",
                 speed_index: int = 4):
        if not policies:
            raise ValueError("no policies")
        self.policies = policies
        self.runners = [make() for _, make in policies]
        self._init_state(self.runners[0].sim, field, speed_index)
        self.key_buttons = {}
        _free_keys({" ", "+", "=", "-", "m", "c", "h", "r"})
        self._build_figure()
        self.update(0)

    @property
    def fields(self) -> tuple[str, ...]:
        return FIELDS

    def _apply_overlays(self) -> None:
        """No overlay switches here: only the arrows follow the field."""
        self.quiver.set_visible(self._arrows())

    # --- layout ------------------------------------------------------------------
    def _build_figure(self) -> None:
        self.fig = plt.figure(figsize=(15, 8.5))
        gs = self.fig.add_gridspec(1, 2, width_ratios=(1.55, 1), left=0.05, right=0.99,
                                   top=0.92, bottom=0.06, wspace=0.12)
        self.ax = self.fig.add_subplot(gs[0, 0])
        self.ax_info = self.fig.add_subplot(gs[0, 1])
        self.ax_info.axis("off")
        ax = self.ax
        ax.set_aspect("equal")
        ax.set_xlabel("x (km east of centre)")
        ax.set_ylabel("y (km north of centre)")
        self._draw_map(ax)
        self._draw_mission(self.runners[0].geometry(), face="white", text="black")

        self.tracks, self.boats, handles = [], [], []
        for i, (name, _) in enumerate(self.policies):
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
        for i, (name, _) in enumerate(self.policies):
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
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)
        try:
            self.fig.canvas.manager.set_window_title("policies: " + ", ".join(
                n for n, _ in self.policies))
        except AttributeError:
            pass

    # --- interaction -------------------------------------------------------------
    def _restart(self) -> None:
        self.runners = [make() for _, make in self.policies]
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
        self._show_field(e.time_index(clock.t_s))

        half = e.half_extent_km
        self.ax.set_xlim(-half, half)
        self.ax.set_ylim(-e.half_extent_y_km, e.half_extent_y_km)
        size = 2 * half * 0.022
        hull = np.array([(0, 1.0), (-0.45, -0.6), (0, -0.35), (0.45, -0.6)]) * size
        for r, tr, boat in zip(self.runners, self.tracks, self.boats):
            s = r.sim
            pts = np.array([(p.x_km, p.y_km) for p in s.track])
            tr.set_data(pts[:, 0], pts[:, 1])
            boat.set_xy(_rotate(hull, s.vessel.heading_deg) + (s.x_km, s.y_km))
            boat.set_alpha(0.45 if r.done and not r.status().accomplished else 1.0)

        self.info.set_text(f"mission time {self.runners[0].status().hours:6.1f} h")
        for txt, block in zip(self.block_texts, self._blocks()):
            txt.set_text(block)
        tstr = np.datetime_as_string(clock.time, unit="m").replace("T", " ")
        state = "PAUSED" if self.paused else ("ALL DONE" if all(r.done for r in self.runners)
                                              else "RUNNING")
        self.title.set_text(f"{len(self.runners)} policies  |  {tstr} UTC  |  {state}  |  "
                            f"x{SPEEDS[self.speed_index] * clock.dt_s / 60:g} min/frame")
        return ()

    @staticmethod
    def _status(st: MissionStatus) -> str:
        if st.done:
            if st.accomplished:
                return "MISSION COMPLETE"
            return f"{st.outcome.upper()}" + (f" ({st.lost_reason})" if st.lost_reason else "")
        if st.failed:
            return "window missed, returning"
        return f"to checkpoint {st.visited + 1}" if st.visited < st.n_checkpoints else "returning"

    def _blocks(self) -> list[str]:
        """Per policy: its state as a few lines (the name is drawn separately); the
        runner's ``brief_lines()`` (action, monitor, weather) if it has them."""
        out = []
        for r in self.runners:
            st, s = r.status(), r.sim
            done = "-" if st.failed else st.visited
            brief = r.brief_lines() if hasattr(r, "brief_lines") else [
                f"action {getattr(r.controller, 'action', '') or '-'}"]
            out.append("\n".join([
                f"   {self._status(st):<26} checkpoints {done}/{st.n_checkpoints}",
                *(f"   {line}" for line in brief),
                f"   damage {s.vessel.damage:4.2f}   SOG {s.sog_mps:4.2f} m/s   track {self._track_km(s):6.1f} km",
            ]))
        return out

    def _info_text(self) -> str:
        return "\n\n".join(self._blocks())

    @staticmethod
    def _track_km(s) -> float:
        return track_length_km([p.x_km for p in s.track], [p.y_km for p in s.track])
