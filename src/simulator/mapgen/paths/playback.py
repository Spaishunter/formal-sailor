"""Sail an expected best path in the engine (``sail``) and animate it (``play``:
``eval-maps --play NAME``), one panel per departure, in step, hours after leaving."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ...engine.environment import Environment
from ...engine.saildrone import Saildrone
from ...engine.simulation import Simulation
from ...utils.angles import angle_diff, bearing_deg
from ...utils.navigation import crab_heading, hold_into_wind
from ...utils.plotting import credit, save_figure
from .search import BestPath


def sail(env: Environment, path: BestPath, start, dt_s: float = 60.0, seed: int = 0,
         limit_h: float = 240.0) -> Simulation:
    """Sail ``path`` in the engine by pure pursuit of its points, close-hauled on the
    nearer tack where the wind has shifted onto the course. The returned simulation
    is still running if the drone got to the last point in time."""
    sim = Simulation(env, Saildrone(), start_xy=tuple(path.xy[0]), start_time=start, dt_s=dt_s, seed=seed,
                     base_cell=env.cell_of(*path.xy[0])[:2])
    t0, i, side = sim.t_s, 1, 0
    sim.moored = True
    while sim.running and sim.t_s - t0 < limit_h * 3600.0:
        if sim.t_s - t0 < path.wait_h * 3600.0:
            hold_into_wind(sim)
            sim.step()
            continue
        if path.hold and i == path.hold[0] + 1 and sim.t_s - t0 < path.hold[1] * 3600.0:
            hold_into_wind(sim)
            sim.step()
            continue
        sim.moored = False
        if path.hold and i == path.hold[0] and sim.in_base:
            i += 1                                    # home: the harbour moors the drone at the cell's edge
            continue
        pos = np.array([sim.x_km, sim.y_km])
        while i < len(path.xy) and (np.hypot(*(path.xy[i] - pos)) < 0.8 or (       # reached, or passed it close by
                i < len(path.xy) - 1 and np.hypot(*(path.xy[i] - pos)) < 4.0
                and (pos - path.xy[i]) @ (path.xy[i] - path.xy[i - 1]) > 0)):
            i += 1
        if i >= len(path.xy):
            break
        course = float(bearing_deg(path.xy[i, 0] - sim.x_km, path.xy[i, 1] - sim.y_km))
        s = sim.sample()
        h, close = crab_heading(sim.vessel, s, course)[0], sim.vessel.pointing_angle_deg + 2.0
        if angle_diff(h, s.wind_from_deg) < close:
            off = {sd: angle_diff(s.wind_from_deg + sd * close, h) - (10.0 if sd == side else 0.0) for sd in (1, -1)}
            side = min(off, key=off.get)
            h = (s.wind_from_deg + side * close) % 360.0
        else:
            side = 0
        sim.vessel.set_control("heading", h)
        sim.step()
    return sim


# --- the animation -----------------------------------------------------------------------
BLUES = ("#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac")    # calm -> strong
PATH, INK, MUTED, LAND, DANGER = "#f47230", "#191919", "#666666", "#b9b6ae", "#dc3c3d"


def play(maps, save: Path | None = None, step_h: float | None = None, fps: int = 12,
         snapshot_h: float | None = None):
    """Animate one ``BehaviourMap`` (a panel per departure) or a list of them (a column
    per map, a row per departure). With ``save`` write an .mp4 or .gif (or a .png of
    hour ``snapshot_h``, default the end), otherwise open a window."""
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib.animation import FFMpegWriter, FuncAnimation, PillowWriter
    from matplotlib.colors import LinearSegmentedColormap

    maps = list(maps) if isinstance(maps, (list, tuple)) else [maps]
    many = len(maps) > 1
    envs = [Environment(m.dataset()) for m in maps]
    rows, cols = (max(len(m.starts) for m in maps), len(maps)) if many else (1, len(maps[0].starts))
    size = 3.0 if many else 4.4
    fig, axes = plt.subplots(rows, cols, figsize=(size * cols + 0.6, (size + 0.55) * rows + 1.1),
                             squeeze=False, facecolor="white")
    for ax in axes.flat:
        ax.axis("off")
    cmap = LinearSegmentedColormap.from_list("wind", BLUES)
    vmax = float(np.ceil(max(e.wind_speed.max() for e in envs)))
    halo = [pe.withStroke(linewidth=4, foreground="white")]
    limit = Saildrone.damage_gust_limit_mps
    panels = []
    for j, (tm, env) in enumerate(zip(maps, envs)):
        half = env.half_extent_km
        ext, q = (-half, half, -half, half), max(1, env.x_km.size // 10)
        X, Y = np.meshgrid(env.x_km[q // 2::q], env.y_km[q // 2::q])
        for k, (st, p) in enumerate(zip(tm.starts, tm.best_paths(env))):
            sim = sail(env, p, st) if p else None
            ax = axes[k, j] if many else axes[0, k]
            img = ax.imshow(env.wind_speed[0], origin="lower", extent=ext, cmap=cmap, vmin=0, vmax=vmax)
            ax.imshow(np.where(env.land, 1.0, np.nan), origin="lower", extent=ext, vmin=0, vmax=1,
                      cmap=LinearSegmentedColormap.from_list("land", [LAND, LAND]), zorder=2)
            gust = ax.imshow(np.zeros((*env.land.shape, 4)), origin="lower", extent=ext, zorder=2.5)
            arrows = ax.quiver(X, Y, np.zeros_like(X), np.zeros_like(X), color="white", scale=17 * vmax,
                               scale_units="width", width=0.004, zorder=3)
            for i, (x, y) in enumerate(tm.checkpoints, 1):
                ax.add_patch(plt.Circle((x, y), max(tm.radius_km, env.cell_km / 2), fill=False, ec=INK,
                                        lw=1.5, zorder=4))
                ax.text(x, y, str(i), ha="center", va="center", color=INK, fontsize=9, path_effects=halo, zorder=7)
            ax.plot(*tm.where("B"), "s", color=INK, mec="white", ms=8, zorder=6)
            if p is not None:
                ax.plot(p.xy[:, 0], p.xy[:, 1], "--", color=PATH, lw=2, zorder=5, path_effects=halo)
            trail, = ax.plot([], [], "-", color=PATH, lw=3, zorder=5.5)
            boat, = ax.plot([], [], marker=(3, 0, 0), color=INK, mec="white", ms=12, ls="", zorder=8)
            ax.set(xlim=ext[:2], ylim=ext[2:])
            case = tm.cases[k] if k < len(tm.cases) else ""
            head = f"Departure {k + 1}" + (f": {case}" if case else "")
            if many:
                head = (f"{tm.name} ({2 * half:.0f} km)\n" if k == 0 else "") + head
            ax.set_title(head, fontsize=8 if many else 10, color=INK, loc="left")
            label = ax.text(0.0, -0.02, "", transform=ax.transAxes, va="top", fontsize=8 if many else 9, color=MUTED)
            panels.append((env, st, p, sim, img, gust, arrows, trail, boat, label, q))

    title = "All test maps" if many else maps[0].name
    H = fig.get_figheight()
    fig.suptitle(f"{title}: expected best path on the true weather", x=0.02, y=1 - 0.12 / H, va="top", ha="left",
                 fontsize=13, color=INK)
    hs = [plt.Line2D([], [], color=PATH, ls="--", lw=2, label="expected best path"),
          plt.Line2D([], [], color=PATH, lw=3, label="sailed in the engine"),
          plt.Line2D([], [], color=INK, marker="s", ls="", label="base"),
          plt.Line2D([], [], color=INK, marker="o", mfc="none", ls="", label="checkpoint area")]
    if any((e.wind_gusts > limit).any() for e in envs):
        hs.append(plt.Rectangle((0, 0), 1, 1, fc=DANGER, alpha=0.5, label="damaging gusts"))
    fig.legend(handles=hs, loc="lower left", ncol=len(hs), fontsize=8, frameon=False, bbox_to_anchor=(0.01, 0.0))
    fig.subplots_adjust(left=0.02, right=1 - 0.75 / fig.get_figwidth(), top=1 - 0.85 / H, bottom=0.65 / H,
                        wspace=0.06, hspace=0.2)
    cb = fig.colorbar(panels[0][4], cax=fig.add_axes((1 - 0.6 / fig.get_figwidth(), 0.25, 0.1 / fig.get_figwidth(), 0.5)))
    cb.set_label("wind speed (m/s)", fontsize=8, color=MUTED)
    cb.ax.tick_params(labelsize=7)
    cb.outline.set_visible(False)
    credit(fig, envs[0])

    def draw(h: float):
        for env, st, p, sim, img, gust, arrows, trail, boat, label, q in panels:
            t0 = env.seconds_since_start(st)            # a panel stops when its drone arrives
            t = min(t0 + h * 3600.0, sim.track[-1].t_s if sim else env.duration_s, env.duration_s)
            i0, i1, w = env._time_weights(t)

            def at(a, i0=i0, i1=i1, w=w):
                return a[i0] * (1 - w) + a[i1] * w

            img.set_data(at(env.wind_speed))
            rgba = np.zeros((*env.land.shape, 4))
            excess = at(env.wind_gusts) - limit                 # darker where the gusts are worse
            rgba[..., :3] = (0.863, 0.235, 0.239)
            rgba[..., 3] = np.where(excess > 0, 0.2 + 0.6 * np.clip(excess / 14.0, 0.0, 1.0), 0.0)
            gust.set_data(rgba)
            sl = slice(q // 2, None, q)
            arrows.set_UVC(-at(env.wind_from_e)[sl, sl], -at(env.wind_from_n)[sl, sl])
            if sim is None:
                label.set_text(f"+{h:.1f} h   no safe route within the limit")
                continue
            tr = [pt for pt in sim.track if pt.t_s <= t]
            trail.set_data([pt.x_km for pt in tr], [pt.y_km for pt in tr])
            boat.set_data([tr[-1].x_km], [tr[-1].y_km])
            boat.set_marker((3, 0, -tr[-1].heading_deg))
            end = (sim.track[-1].t_s - sim.track[0].t_s) / 3600.0
            done = "arrived" if sim.running else sim.status.value
            label.set_text(f"+{min(h, end):.1f} h   " + (f"{done} after {end:.1f} h" if h >= end else
                                               "waiting in harbour" if h < p.wait_h or (
                                                   p.hold and p.hours[p.hold[0]] <= h < p.hold[1]) else "sailing"))

    last = max([(s[3].track[-1].t_s - s[3].track[0].t_s) / 3600.0 for s in panels if s[3]] or [24.0])
    if save is not None:
        save.parent.mkdir(parents=True, exist_ok=True)
    if save is not None and save.suffix.lower() == ".png":
        draw(last if snapshot_h is None else snapshot_h)
        save_figure(fig, save)
        return save
    step_h = step_h or (0.5 if many else 0.25)
    frames = np.r_[np.zeros(fps), np.arange(0.0, last + step_h, step_h), np.full(2 * fps, last + step_h)]
    anim = FuncAnimation(fig, draw, frames=frames, interval=1000 / fps, repeat=True)
    if save is None:
        plt.show()
        return None
    anim.save(save, writer=FFMpegWriter(fps=fps, extra_args=["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p"])
              if save.suffix.lower() == ".mp4" else PillowWriter(fps=fps), dpi=110)
    plt.close(fig)
    return save
