"""Interactive matplotlib viewer with manual control of the vessel, or a policy at
the helm.

Right-hand panels:
- **background**: radio buttons choosing the map field (wind, waves, current,
  damage risk, none; in policy mode also the planner's return risk);
- **overlays**: check boxes switching each overlay on or off;
- **vessel controls**: the buttons the vessel defines (``Vessel.buttons``), a
  slider per control (``Vessel.controls``), and simulation buttons. In policy
  mode the controller steers, so only the simulation buttons are shown.

Every vessel button with a ``key`` also works from the keyboard. Global keys:

    space   pause / resume          + / -   faster / slower
    m       cycle background field  z       zoom on the vessel / whole map
    c       current on / back to the previous field
    h       risk on / back (damage probability per hour; in policy mode also
            the planner's return risk 1 - V_ret)
    r       restart the run (needs a ``restart`` function)

With a ``MissionRunner`` (``planner.execute``, or ``rhplan.runner.RHMissionRunner``)
the runner's controller, e.g. the synthesised policy, sails the drone instead
of the keyboard, and the viewer draws the base, the checkpoints and the mission
state.
"""

from __future__ import annotations

import textwrap

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.colors import ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Polygon, Rectangle, Wedge
from matplotlib.widgets import Button, CheckButtons, RadioButtons, Slider

from ..engine.simulation import Simulation

SPEEDS = (1, 2, 5, 10, 20, 60)          # simulation steps per frame
FIELDS = ("wind", "waves", "current", "risk", "none")
RETURN_RISK = "return risk"             # policy mode only
RISK_FIELDS = ("risk", RETURN_RISK)     # backgrounds without arrows
#: overlay name -> shown at start
OVERLAYS = {
    "track": True,
    "vessel": True,
    "no-go cone": True,
    "commanded heading": True,
    "course over ground": True,
    "field arrows": True,
    "land": True,
    "cell grid": False,
    "damage risk": False,
}
ZOOM_HALF_KM = 15.0
KN = 1.0 / 0.514444
RISK_MIN_PER_H = 1e-3                   # damage-risk overlay hides cells below this


def _free_keys(keys: set[str]) -> None:
    """Remove our keys from matplotlib's default shortcuts (e.g. 'left' = back)."""
    for name in list(plt.rcParams):
        if name.startswith("keymap."):
            plt.rcParams[name] = [k for k in plt.rcParams[name] if k not in keys]


def _rotate(points: np.ndarray, heading_deg: float) -> np.ndarray:
    """Rotate (x, y) points given with the bow along +y to a compass heading."""
    h = np.radians(heading_deg)
    c, s = np.cos(h), np.sin(h)
    return np.column_stack([points[:, 0] * c + points[:, 1] * s,
                            -points[:, 0] * s + points[:, 1] * c])


class Viewer:
    def __init__(self, sim: Simulation, field: str = "wind", speed_index: int = 2,
                 overlays: dict[str, bool] | None = None, runner=None,
                 state_names: list[str] | None = None, restart=None, label: str = ""):
        self.label = label              # shown first in the title, e.g. the policy folder
        self.restart = restart          # () -> new Simulation, or new MissionRunner in policy mode
        self.restarts = 0
        self.runner = runner
        self.state_names = state_names
        self.sim = sim = runner.sim if runner is not None else sim
        self.env = sim.env
        if field not in self.fields:
            raise ValueError(f"field must be one of {self.fields}")
        self.field = field
        self._before_current = "wind" if field == "current" else field
        self._before_risk = "wind" if field in RISK_FIELDS else field
        self.speed_index = speed_index
        self.paused = False
        self.zoomed = False
        self.overlays = dict(OVERLAYS)
        for name, on in (overlays or {}).items():
            if name not in OVERLAYS:
                raise KeyError(f"unknown overlay {name!r}; known: {list(OVERLAYS)}")
            self.overlays[name] = on
        self._shown_ti = -1
        self._shown_field = ""
        self._shown_key = None
        self._risk_ti = -1
        self._syncing = False

        # in policy mode the controller steers: no vessel keys or buttons
        self.key_buttons = ({} if runner is not None
                            else {b.key: b for b in sim.vessel.buttons if b.key})
        _free_keys(set(self.key_buttons) | {" ", "+", "=", "-", "m", "z", "c", "h", "r"})

        self._grid = None
        try:
            from ..mapbuilder.grid import GridSpec
            a = self.env.ds.attrs
            self._grid = GridSpec(float(a["grid_centre_lat"]), float(a["grid_centre_lon"]),
                                  self.env.cell_km, self.env.x_km.size)
        except (KeyError, ValueError):
            pass

        self._build_figure()
        self._build_panels()
        self._apply_overlays()
        self.update(0, advance=False)

    # --- fields ---------------------------------------------------------------
    @property
    def fields(self) -> tuple[str, ...]:
        if self.runner is not None and (hasattr(self.runner.controller, "V_ret")
                                        or hasattr(self.runner, "risk_map")):
            return FIELDS + (RETURN_RISK,)
        return FIELDS

    def damage_risk(self, ti: int) -> np.ndarray:
        """Probability of a damage event within one hour in every cell, for beam
        seas (the worst heading), from the vessel's hazard model. NaN on land."""
        e, v = self.env, self.sim.vessel
        gust = np.maximum(0.0, np.nan_to_num(e.wind_gusts[ti]) - v.damage_gust_limit_mps)
        wave = np.maximum(0.0, np.nan_to_num(e.wave_height[ti]) - v.damage_wave_limit_m)
        rate = (v.damage_base_per_h + v.damage_gust_coeff * gust ** 2
                + v.damage_wave_coeff * (1.0 + v.damage_beam_coeff) * wave ** 2)
        out = 1.0 - np.exp(-rate)
        out[e.land] = np.nan
        return out

    def return_risk(self) -> np.ndarray:
        """1 - V_ret*(t, w, d, c) on the grid for the drone's current step,
        weather state and damage: the planner's probability of not getting home
        from each cell. NaN outside the MDP cells. A runner with ``risk_map()``
        (the receding-horizon planner, ``rhplan.runner.RHMissionRunner``)
        supplies its own map: 1 - V_safe of the current window."""
        r = self.runner
        if hasattr(r, "risk_map"):
            m = r.risk_map()
            return np.full(self.env.land.shape, np.nan) if m is None else m
        st = r.state(False)
        V = r.controller.V_ret
        t = min(st.t_step, V.shape[0] - 1)
        idx = r.rs.index
        out = np.full(idx.shape, np.nan)
        ok = idx >= 0
        out[ok] = 1.0 - V[t, st.w, st.d, idx[ok]]
        return out

    def _field_key(self, ti: int):
        if self.field == RETURN_RISK:
            if hasattr(self.runner, "risk_key"):
                return (self.field, self.runner.risk_key())
            st = self.runner.state(False)
            return (self.field, st.t_step, st.w, st.d)
        return (self.field, ti)

    def _field_values(self, ti: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(magnitude, east, north) of the arrows: downwind / wave travel / current flow."""
        e = self.env
        if self.field in RISK_FIELDS:
            m = self.damage_risk(ti) if self.field == "risk" else self.return_risk()
            return m, np.zeros_like(m), np.zeros_like(m)
        if self.field == "wind":
            return e.wind_speed[ti], -e.wind_from_e[ti], -e.wind_from_n[ti]
        if self.field == "waves":
            return e.wave_height[ti], -e.wave_e[ti], -e.wave_n[ti]
        if self.field == "current":
            return np.hypot(e.current_u[ti], e.current_v[ti]), e.current_u[ti], e.current_v[ti]
        z = np.zeros_like(e.wind_speed[ti])
        return np.full_like(z, np.nan), z, z

    def _field_scale(self) -> tuple[float, str, str]:
        e = self.env
        if self.field == "wind":
            return float(np.nanpercentile(e.wind_speed, 99.5)), "wind speed (m/s)", "viridis"
        if self.field == "waves":
            return float(np.nanpercentile(e.wave_height, 99.5)), "wave height (m)", "Blues"
        if self.field == "current":
            cs = np.hypot(e.current_u, e.current_v)
            return float(np.nanpercentile(cs, 99.5)), "current speed (m/s)", "PuBuGn"
        if self.field == "risk":
            v = self.sim.vessel
            hi = max(float(np.nanmax([np.nanmax(self.damage_risk(i))
                                      for i in range(0, e.times.size, 6)])), 1e-3)
            return hi, f"damage probability per hour, beam seas ({v.name})", "Reds"
        if self.field == RETURN_RISK and hasattr(self.runner, "risk_threshold"):
            d = self.runner.risk_threshold
            return (2 * d, f"loss risk 1 - V_safe (bound δ = {d:.2g} mid-scale: R_δ edge)", "Reds")
        if self.field == RETURN_RISK:
            thr = 1.0 - self.runner.controller.p
            return (2 * thr, f"return risk 1 - V_ret (monitor threshold {thr:.2g} mid-scale)",
                    "Reds")
        return 1.0, "", "Greys"

    # --- layout -----------------------------------------------------------------
    def _build_figure(self) -> None:
        self.fig = plt.figure(figsize=(16, 9))
        e = self.env
        ax = self.ax = self.fig.add_axes((0.04, 0.07, 0.47, 0.84))
        ax.set_aspect("equal")
        ax.set_xlabel("x (km east of centre)")
        ax.set_ylabel("y (km north of centre)")
        mag, _, _ = self._field_values(0)
        self.mesh = ax.pcolormesh(e.x_km, e.y_km, mag, shading="nearest")
        self.cbar = self.fig.colorbar(self.mesh, ax=ax, fraction=0.04, pad=0.01)

        self.risk_mesh = ax.pcolormesh(e.x_km, e.y_km, np.ma.masked_all(e.land.shape),
                                       shading="nearest", cmap="Reds", vmin=0, vmax=0.1,
                                       alpha=0.55, zorder=2)
        land = np.ma.masked_where(~e.land, np.ones_like(e.land, float))
        self.land_mesh = ax.pcolormesh(e.x_km, e.y_km, land, shading="nearest",
                                       cmap=ListedColormap(["#b08b5a"]), zorder=2)
        h = e.half_extent_km
        edges = np.linspace(-h, h, e.x_km.size + 1)
        segs = ([[(x, -h), (x, h)] for x in edges] + [[(-h, y), (h, y)] for y in edges])
        self.grid_lines = LineCollection(segs, colors="black", linewidths=0.3, alpha=0.4,
                                         zorder=2)
        ax.add_collection(self.grid_lines)

        step = max(1, e.x_km.size // 15)
        self._qsl = (slice(None, None, step), slice(None, None, step))
        qx, qy = np.meshgrid(e.x_km[self._qsl[1]], e.y_km[self._qsl[0]])
        self.quiver = ax.quiver(qx, qy, np.zeros_like(qx), np.zeros_like(qy),
                                color="white", alpha=0.7, zorder=3, pivot="middle",
                                angles="xy", scale_units="xy",
                                scale=1.0 / (0.6 * step * e.cell_km))

        self.track_line = Line2D([], [], color="#ff5050", lw=1.5, zorder=4)
        ax.add_line(self.track_line)
        self.nogo = Wedge((0, 0), 1.0, 0, 1, color="red", alpha=0.18, zorder=4)
        ax.add_patch(self.nogo)
        self.cmd_line = Line2D([], [], color="yellow", ls="--", lw=1.2, zorder=5)
        self.cog_line = Line2D([], [], color="#00e0ff", lw=1.2, zorder=5)
        ax.add_line(self.cmd_line)
        ax.add_line(self.cog_line)
        self.boat = Polygon(np.zeros((4, 2)), closed=True, facecolor="orange",
                            edgecolor="black", zorder=6)
        ax.add_patch(self.boat)
        if self.runner is not None:
            self._build_mission()

        p = self.ax_polar = self.fig.add_axes((0.585, 0.58, 0.17, 0.30), projection="polar")
        p.set_theta_zero_location("N")
        p.set_theta_direction(-1)
        self.polar_line, = p.plot([], [], color="tab:blue", label="flat water")
        self.polar_now, = p.plot([], [], "o", color="red", label="now")
        self.polar_nogo = None
        p.set_rlim(0, self.sim.vessel.max_speed_mps)
        p.tick_params(labelsize=7)
        p.legend(loc="upper center", bbox_to_anchor=(0.5, -0.06), ncol=2, fontsize=7,
                 frameon=False)

        self.ax_info = self.fig.add_axes((0.785, 0.38, 0.21, 0.55))
        self.ax_info.axis("off")
        self.info = self.ax_info.text(0.0, 1.0, "", va="top", ha="left",
                                      family="monospace", fontsize=8,
                                      transform=self.ax_info.transAxes)
        self.title = self.fig.suptitle("", fontsize=12)
        self.fig.text(0.99, 0.01, self.env.attribution, ha="right", fontsize=7, color="grey")
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)
        if self.label:
            try:
                self.fig.canvas.manager.set_window_title(self.label)
            except AttributeError:                       # no window manager (Agg)
                pass

    def _build_mission(self) -> None:
        """Base cell and checkpoint cells of the runner's scenario."""
        e, rs = self.env, self.runner.rs
        iy, ix = rs.base_cell
        h = e.cell_km / 2
        self.ax.add_patch(Rectangle((e.x_km[ix] - h, e.y_km[iy] - h), 2 * h, 2 * h, fill=False,
                                    edgecolor="black", lw=2, zorder=5))
        self.ax.text(e.x_km[ix], e.y_km[iy] - h, "base", ha="center", va="top", fontsize=8,
                     zorder=5)
        sc = rs.scenario
        self.cp_patches = []                 # per checkpoint: the accepted cells
        for n, cp in enumerate(sc.checkpoints):
            cells = []
            for iy, ix in rs.cells[rs.checkpoint_cells[n]]:
                r = Rectangle((e.x_km[ix] - h, e.y_km[iy] - h), 2 * h, 2 * h, lw=1.2,
                              facecolor="red", edgecolor="red", alpha=0.35, zorder=4)
                self.ax.add_patch(r)
                cells.append(r)
            self.ax.text(cp.x_km, cp.y_km, str(n + 1), ha="center", va="center",
                         fontsize=10, weight="bold", color="white", zorder=5)
            self.cp_patches.append(cells)

    def _update_mission(self) -> None:
        k, m = self.runner.k, self.runner.mission
        for n, cells in enumerate(self.cp_patches):
            colour = ("grey" if k == m.failed else
                      "lime" if n < k else "yellow" if n == k else "red")
            for c in cells:
                c.set_facecolor(colour)
                c.set_edgecolor(colour)
                c.set_alpha(0.45 if n == k else 0.3)

    def _panel_axes(self, rect, title: str):
        a = self.fig.add_axes(rect)
        a.set_title(title, fontsize=9, loc="left")
        return a

    def _build_panels(self) -> None:
        self.widgets: list = []          # keep references, or the widgets stop working
        fields = self.fields

        # background field (radio) and overlays (check boxes)
        ax_r = self._panel_axes((0.575, 0.30, 0.09, 0.20), "background")
        self.radio = RadioButtons(ax_r, fields, active=fields.index(self.field))
        for t in self.radio.labels:
            t.set_fontsize(8)
        self.radio.on_clicked(self.set_field)
        ax_c = self._panel_axes((0.675, 0.07, 0.105, 0.43), "overlays")
        names = list(OVERLAYS)
        self.checks = CheckButtons(ax_c, names, [self.overlays[n] for n in names])
        for t in self.checks.labels:
            t.set_fontsize(8)
        self.checks.on_clicked(lambda name: self.set_overlay(name, not self.overlays[name]))
        self.widgets += [self.radio, self.checks]

        # vessel controls: buttons from the vessel, sliders from its ControlSpecs
        # (manual mode only: in policy mode the controller steers)
        v = self.sim.vessel
        x0, y_top, w_area = 0.79, 0.33, 0.20
        cols = 3
        bw, bh, gap = (w_area - (cols - 1) * 0.004) / cols, 0.032, 0.004
        self.vessel_buttons: dict[str, Button] = {}
        self.sliders: dict[str, Slider] = {}
        y = y_top
        if self.runner is None:
            self.fig.text(x0, y_top + 0.005, f"vessel controls: {v.name}", fontsize=9)
            for i, b in enumerate(v.buttons):
                r, c = divmod(i, cols)
                ax_b = self.fig.add_axes((x0 + c * (bw + gap), y_top - (r + 1) * (bh + gap), bw, bh))
                label = b.label + (f"  [{b.key}]" if b.key else "")
                btn = Button(ax_b, label)
                btn.label.set_fontsize(7.5)
                btn.on_clicked(lambda _e, lab=b.label: self.press(lab))
                self.vessel_buttons[b.label] = btn
            rows = -(-len(v.buttons) // cols)
            y = y_top - rows * (bh + gap) - 0.012
            for spec in v.controls:
                y -= 0.03
                ax_s = self.fig.add_axes((x0 + 0.06, y, w_area - 0.10, 0.022))
                s = Slider(ax_s, spec.label, spec.minimum, spec.maximum,
                           valinit=v.get_control(spec.name), valstep=1.0)
                s.label.set_fontsize(8)
                s.valtext.set_fontsize(8)
                s.on_changed(lambda val, name=spec.name: self._slider_changed(name, val))
                self.sliders[spec.name] = s

        # simulation buttons
        y -= 0.05
        sim_buttons = [("pause [space]", self.toggle_pause), ("slower [-]", self.slower),
                       ("faster [+]", self.faster), ("zoom [z]", self.toggle_zoom)]
        if self.restart is not None:
            sim_buttons.append(("restart [r]", self._restart))
        n = len(sim_buttons)
        sw = (w_area - (n - 1) * gap) / n
        self.sim_buttons: dict[str, Button] = {}
        for i, (label, fn) in enumerate(sim_buttons):
            ax_b = self.fig.add_axes((x0 + i * (sw + gap), y, sw, bh))
            btn = Button(ax_b, label)
            btn.label.set_fontsize(7 if n <= 4 else 6.3)
            btn.on_clicked(lambda _e, fn=fn: (fn(), self._redraw()))
            self.sim_buttons[label.split(" ")[0]] = btn
        self.widgets += [*self.vessel_buttons.values(), *self.sliders.values(),
                         *self.sim_buttons.values()]

    # --- actions (used by widgets, keys and tests) ---------------------------------
    def press(self, label: str) -> None:
        """Run one of the vessel's buttons."""
        self.sim.vessel.press(label, self.sim.sample())
        self._redraw()

    def _slider_changed(self, name: str, value: float) -> None:
        if not self._syncing:
            self.sim.vessel.set_control(name, value)
            self._redraw()

    def set_field(self, field: str) -> None:
        if field not in self.fields:
            raise ValueError(f"field must be one of {self.fields}")
        self.field = field
        self._sync_radio()
        self._redraw()

    def _sync_radio(self) -> None:
        """Keep the background radio buttons on ``self.field`` (after a key press)."""
        radio = getattr(self, "radio", None)
        if radio is None or self.field not in self.fields:
            return
        i = self.fields.index(self.field)
        if radio.value_selected != self.field:
            radio.eventson = False
            radio.set_active(i)
            radio.eventson = True

    def set_overlay(self, name: str, on: bool) -> None:
        if name not in self.overlays:
            raise KeyError(f"unknown overlay {name!r}")
        self.overlays[name] = on
        status = self.checks.get_status()
        i = list(OVERLAYS).index(name)
        if status[i] != on:              # keep the check box in sync (e.g. called from code)
            self.checks.eventson = False
            self.checks.set_active(i)
            self.checks.eventson = True
        self._apply_overlays()
        self._redraw()

    def toggle_pause(self) -> None:
        self.paused = not self.paused

    def faster(self) -> None:
        self.speed_index = min(len(SPEEDS) - 1, self.speed_index + 1)

    def slower(self) -> None:
        self.speed_index = max(0, self.speed_index - 1)

    def toggle_zoom(self) -> None:
        self.zoomed = not self.zoomed

    def _apply_overlays(self) -> None:
        o = self.overlays
        self.track_line.set_visible(o["track"])
        self.boat.set_visible(o["vessel"])
        self.nogo.set_visible(o["no-go cone"])
        self.cmd_line.set_visible(o["commanded heading"])
        self.cog_line.set_visible(o["course over ground"])
        self.quiver.set_visible(o["field arrows"] and self._arrows())
        self.land_mesh.set_visible(o["land"])
        self.grid_lines.set_visible(o["cell grid"])
        self.risk_mesh.set_visible(o["damage risk"])

    def _arrows(self) -> bool:
        """Does the background field have directions to draw?"""
        return self.field not in RISK_FIELDS and self.field != "none"

    def on_key(self, event) -> None:
        key = event.key
        if key in self.key_buttons:
            self.sim.vessel.press(self.key_buttons[key].label, self.sim.sample())
        elif key == " ":
            self.toggle_pause()
        elif key in ("+", "="):
            self.faster()
        elif key == "-":
            self.slower()
        elif key == "m":
            f = self.fields
            self.field = f[(f.index(self.field) + 1) % len(f)] if self.field in f else f[0]
        elif key == "h":
            risks = RISK_FIELDS if RETURN_RISK in self.fields else ("risk",)
            if self.field == risks[-1]:
                self.field = self._before_risk
            elif self.field in risks:
                self.field = risks[risks.index(self.field) + 1]
            else:
                self._before_risk, self.field = self.field, "risk"
        elif key == "c":
            if self.field == "current":
                self.field = self._before_current
            else:
                self._before_current, self.field = self.field, "current"
        elif key == "r":
            if self.restart is None:
                return
            self._restart()
        elif key == "z":
            self.toggle_zoom()
        else:
            return
        self._sync_radio()
        self._redraw()

    def _restart(self) -> None:
        """Start the run again: a fresh simulation (or mission) from the restart function."""
        if self.restart is None:
            return
        new = self.restart()
        if self.runner is not None:
            self.runner, self.sim = new, new.sim
        else:
            self.sim = new
        self.restarts += 1
        self._shown_ti = -1                       # redraw the background for the start hour
        self._risk_ti = -1

    def _redraw(self) -> None:
        self.update(None, advance=False)
        self.fig.canvas.draw_idle()

    # --- drawing ------------------------------------------------------------------
    def update(self, _frame, advance: bool = True):
        sim, v, e = self.sim, self.sim.vessel, self.env
        if advance and not self.paused:
            if self.runner is not None:
                for _ in range(SPEEDS[self.speed_index]):
                    if not self.runner.step():
                        break
            elif sim.running:
                sim.run(SPEEDS[self.speed_index])
        if self.runner is not None:
            self._update_mission()
        s = sim.sample()

        ti = e.time_index(sim.t_s)
        key = self._field_key(ti)
        if key != self._shown_key or self._shown_ti < 0:
            mag, ue, vn = self._field_values(ti)
            if self.field != self._shown_field:
                vmax, label, cmap = self._field_scale()
                self.mesh.set_cmap(cmap)
                self.mesh.set_clim(0, vmax if np.isfinite(vmax) and vmax > 0 else 1)
                self.cbar.set_label(label)
                self._apply_overlays()
            self.mesh.set_array(np.ma.masked_invalid(mag))
            if self._arrows():
                with np.errstate(invalid="ignore", divide="ignore"):
                    norm = np.hypot(ue, vn)
                    ue, vn = ue / norm, vn / norm
                self.quiver.set_UVC(np.nan_to_num(ue[self._qsl]), np.nan_to_num(vn[self._qsl]))
            self._shown_ti, self._shown_field, self._shown_key = ti, self.field, key
        if self.overlays["damage risk"] and ti != self._risk_ti:
            risk = self.damage_risk(ti)
            self.risk_mesh.set_array(np.ma.masked_where(~(risk >= RISK_MIN_PER_H), risk))
            self._risk_ti = ti

        x, y = sim.x_km, sim.y_km
        half = ZOOM_HALF_KM if self.zoomed else e.half_extent_km
        cx, cy = (x, y) if self.zoomed else (0.0, 0.0)
        self.ax.set_xlim(cx - half, cx + half)
        self.ax.set_ylim(cy - half, cy + half)
        size = 2 * half * 0.025
        r = 2 * half * 0.08

        tr = np.array([(p.x_km, p.y_km) for p in sim.track])
        self.track_line.set_data(tr[:, 0], tr[:, 1])
        hull = np.array([(0, 1.0), (-0.45, -0.6), (0, -0.35), (0.45, -0.6)]) * size
        self.boat.set_xy(_rotate(hull, v.heading_deg) + (x, y))

        self.nogo.set_center((x, y))
        self.nogo.set_radius(r)
        self.nogo.set_theta1(90 - (s.wind_from_deg + v.pointing_angle_deg))
        self.nogo.set_theta2(90 - (s.wind_from_deg - v.pointing_angle_deg))

        cmd = v.commanded_heading_deg
        if cmd is None:
            self.cmd_line.set_data([], [])
        else:
            c = np.radians(cmd)
            self.cmd_line.set_data([x, x + 1.3 * r * np.sin(c)], [y, y + 1.3 * r * np.cos(c)])
        cog = np.radians(sim.cog_deg)
        k = r * min(1.5, sim.sog_mps / max(v.max_speed_mps, 1e-6) * 3)
        self.cog_line.set_data([x, x + k * np.sin(cog)], [y, y + k * np.cos(cog)])

        twa_grid = np.linspace(-180, 180, 181)
        sp = [v.polar_speed(a, s.wind_speed) for a in twa_grid]
        self.polar_line.set_data(np.radians(twa_grid), sp)
        twa = v.true_wind_angle(s)
        self.polar_now.set_data([np.radians(twa)], [v.speed_mps])
        if self.polar_nogo is not None:
            self.polar_nogo.remove()
        pa = np.radians(np.linspace(-v.pointing_angle_deg, v.pointing_angle_deg, 30))
        self.polar_nogo = self.ax_polar.fill_between(pa, 0, v.max_speed_mps,
                                                     color="red", alpha=0.15)
        self.ax_polar.set_title(f"speed polar, wind from top\nTWS {s.wind_speed:.1f} m/s",
                                fontsize=8)

        self._sync_sliders()
        self.info.set_text(self._info_text(s, twa))
        tstr = np.datetime_as_string(sim.time, unit="m").replace("T", " ")
        state = "PAUSED" if self.paused and sim.running else sim.status.value.upper()
        if self.runner is not None and self.runner.done:
            res = self.runner.result
            state = "MISSION " + ("COMPLETE" if res.mission else
                                  f"{res.outcome.upper()} ({res.k_final}/{self.runner.mission.n_cp})")
        self.title.set_text(f"{self.label + '  |  ' if self.label else ''}{v.name}  |  {tstr} UTC  |  "
                            f"{state}  |  x{SPEEDS[self.speed_index] * sim.dt_s / 60:g} min/frame")
        self.sim_buttons["pause"].label.set_text(
            "resume [space]" if self.paused else "pause [space]")
        return ()

    def _sync_sliders(self) -> None:
        """Move sliders to the vessel's control values without re-triggering them."""
        self._syncing = True
        try:
            for name, s in self.sliders.items():
                val = self.sim.vessel.get_control(name)
                if abs(s.val - val) > 1e-9:
                    s.set_val(val)
        finally:
            self._syncing = False

    def help_lines(self) -> list[str]:
        lines = []
        if self.runner is not None:
            lines.append(f"controller: {self.runner.controller.name}")
        lines += ["keys: space pause, +/- speed,", "      m background, c current,",
                  "      h risk, z zoom"]
        if self.restart is not None:
            lines[-1] += ", r restart"
        return lines

    def _info_text(self, s, twa: float) -> str:
        sim, v = self.sim, self.sim.vessel
        pos = f"x {sim.x_km:7.1f} km  y {sim.y_km:7.1f} km"
        if self._grid is not None:
            lat, lon = self._grid.unproject(sim.x_km, sim.y_km)
            pos += f"\n({float(lat):.3f}°, {float(lon):.3f}°)"
        if self.runner is not None:
            ctrl = "\n".join(self._mission_lines())
        else:
            ctrl = "\n".join(f"{c.label:<15}{v.get_control(c.name):7.1f} {c.units}"
                             for c in v.controls)
        side = "stbd" if twa >= 0 else "port"
        lines = [
            pos, "",
            ctrl,
            f"{'heading':<15}{v.heading_deg:7.1f} deg",
            f"{'speed (water)':<15}{v.speed_mps:7.2f} m/s ({v.speed_mps * KN:4.1f} kn)",
            f"{'SOG / COG':<15}{sim.sog_mps:7.2f} m/s  {sim.cog_deg:5.1f} deg",
            f"{'TWA':<15}{abs(twa):7.1f} deg {side}"
            + ("  NO-GO" if abs(twa) < v.pointing_angle_deg else ""),
            f"{'damage':<15}{v.damage:7.2f}   p/h {v.damage_probability(s, 3600):.4f}",
            "",
            f"{'wind':<9}{s.wind_speed:5.1f} m/s from {s.wind_from_deg:5.1f}",
            f"{'gusts':<9}{s.wind_gusts:5.1f} m/s",
            f"{'waves':<9}{s.wave_height:5.1f} m from {s.wave_from_deg:5.1f}, {s.wave_period:.0f} s",
            f"{'swell':<9}{s.swell_height:5.1f} m from {s.swell_from_deg:5.1f}",
            f"{'current':<9}{s.current_speed:5.2f} m/s to {s.current_to_deg:5.1f}",
            f"{'wave factor':<15}{v.wave_factor(s, v.heading_deg):5.2f}",
            "",
            *self.help_lines(),
        ]
        if sim.events:
            lines += ["", "events:"]
            for t, msg in sim.events[-3:]:
                stamp = np.datetime_as_string(self.env.time_at(t), unit="m")[5:].replace("T", " ")
                lines += textwrap.wrap(f"{stamp} {msg}", 40, initial_indent=" ",
                                       subsequent_indent="   ")
        return "\n".join(lines)

    def _mission_lines(self) -> list[str]:
        r = self.runner
        if hasattr(r, "info_lines"):
            return r.info_lines()
        m, sc = r.mission, r.rs.scenario
        st = r.state(False)
        name = (self.state_names[st.w] if self.state_names and st.w < len(self.state_names)
                else str(st.w))
        if r.k < m.n_cp:
            cp = sc.checkpoints[r.k]
            goal = f"checkpoint {r.k + 1}/{m.n_cp} in {cp.open_h:g}-{cp.close_h:g} h"
        elif r.k == m.n_cp:
            goal = "all visited: return to base"
        else:
            goal = "window missed: return to base"
        lines = [f"{'mission time':<15}{r.hours:7.1f} h   MDP step {st.t_step}",
                 f"{'goal':<15}{goal}",
                 f"{'weather state':<15}{name}"]
        ctl = r.controller
        if hasattr(ctl, "v_ret"):
            mon = "return policy" if ctl.below else "mission policy"
            lines += [f"{'policy action':<15}{ctl.action or '-'}",
                      f"{'V_ret monitor':<15}{ctl.v_ret:7.3f}  (p = {ctl.p:g}) -> {mon}"]
            if r.result.predicted is not None:
                pm, pr = r.result.predicted
                lines.append(f"{'predicted':<15}Pr(mis) {pm:.3f}  Pr(ret) {pr:.3f}")
        lines += [f" t+{t:5.1f} h  {msg[:38]}" for t, msg in r.ctx.log[-3:]]
        return lines

    def show(self) -> None:
        from matplotlib.animation import FuncAnimation
        self.anim = FuncAnimation(self.fig, self.update, interval=50, cache_frame_data=False)
        plt.show()
