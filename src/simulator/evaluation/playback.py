"""Play a test map with its expected best path: ``eval-maps --play NAME``.

The best path is computed, not drawn by hand: ``best_path`` searches the fastest
route on the TRUE weather that never enters damaging conditions, with the
engine's own polar, current and hazard model. ``sail`` then sails it in the real
engine, and ``play`` shows one panel per departure, in step, hours after leaving.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..engine.environment import Environment
from ..engine.saildrone import Saildrone
from ..engine.simulation import Simulation
from ..engine.vessel import Vessel
from ..utils.angles import angle_diff, bearing_deg
from ..utils.navigation import hold_into_wind

#: 32 directions on the half-cell lattice
MOVES = tuple((dy, dx) for dy in range(-3, 4) for dx in range(-3, 4)
              if math.gcd(dy, dx) == 1)
BIN_S = 1800.0                  # edge times are cached per half hour


@dataclass
class BestPath:
    xy: np.ndarray              # [n, 2] km
    hours: np.ndarray           # [n] hours after the departure time
    wait_h: float               # time spent in harbour first
    hold: tuple[int, float] | None = None     # back in harbour at point i, held until this hour

    @property
    def total_h(self) -> float:
        return float(self.hours[-1])


def crab_heading(vessel: Vessel, s, course: float) -> tuple[float, float]:
    """(heading, speed over ground in m/s) that makes good ``course`` in sample ``s``."""
    r = math.radians(course)
    across = s.current_u * math.cos(r) - s.current_v * math.sin(r)      # + to the right
    along = s.current_u * math.sin(r) + s.current_v * math.cos(r)
    h, stw = course, vessel.target_speed(s, course)
    for _ in range(3):
        if stw <= abs(across) + 1e-6:
            return course, 0.0 if abs(across) > 1e-6 else max(0.0, stw + along)
        h = course - math.degrees(math.asin(across / stw))
        stw = vessel.target_speed(s, h)
    if stw <= abs(across):
        return h % 360.0, 0.0
    return h % 360.0, max(0.0, math.sqrt(stw ** 2 - across ** 2) + along)


class _Lattice:
    """Nodes every half cell (cell centres included); moves keep ``margin_km`` of water."""

    def __init__(self, env: Environment, vessel: Vessel, margin_km: float, hazard_max: float):
        self.env, self.vessel, self.hazard_max = env, vessel, hazard_max
        self.step = env.cell_km / 2
        self.n = 2 * env.x_km.size - 1
        self.margin = margin_km
        self._clear: dict = {}
        self._dur: dict = {}
        self._bad: dict = {}

    def damaging(self, t_s: float, x: float, y: float) -> bool:
        """Whether the gusts at (x, y) alone exceed ``hazard_max`` (the keep-away check
        beside a move; a cached grid per time step, much cheaper than ``env.sample``)."""
        env, v = self.env, self.vessel
        ti = env.time_index(t_s)
        if ti not in self._bad:
            excess = np.maximum(env.wind_gusts[ti] - getattr(v, "damage_gust_limit_mps", np.inf), 0.0)
            self._bad[ti] = getattr(v, "damage_gust_coeff", 0.0) * excess ** 2 > self.hazard_max
        h = env.half_extent_km
        ix, iy = int((x + h) // env.cell_km), int((y + h) // env.cell_km)
        n = env.x_km.size
        return bool(self._bad[ti][min(max(iy, 0), n - 1), min(max(ix, 0), n - 1)])

    def xy(self, node):
        return (float(self.env.x_km[0]) + node[1] * self.step, float(self.env.y_km[0]) + node[0] * self.step)

    def node(self, x, y):
        return (round((y - float(self.env.y_km[0])) / self.step), round((x - float(self.env.x_km[0])) / self.step))

    def clear(self, node, m) -> bool:
        k = (node, m)
        if k not in self._clear:
            x, y = self.xy(node)
            dy, dx = MOVES[m]
            d = math.hypot(dy, dx)
            ok = True
            for f in np.linspace(0.0, 1.0, 7):
                for o in (-self.margin, 0.0, self.margin):
                    px, py = x + f * dx * self.step + o * dy / d, y + f * dy * self.step - o * dx / d
                    iy, ix, inside = self.env.cell_of(px, py)
                    ok = ok and inside and not self.env.land[iy, ix]
            self._clear[k] = ok
        return self._clear[k]

    def duration(self, node, m, t_s: float) -> float:
        """Seconds to sail move ``m`` from ``node`` at ``t_s``; inf if impossible or dangerous."""
        b = int(t_s // BIN_S)
        k = (node, m, b)
        if k not in self._dur:
            x, y = self.xy(node)
            dy, dx = MOVES[m]
            course = float(bearing_deg(dx, dy))
            t, leg = (b + 0.5) * BIN_S, math.hypot(dy, dx) * self.step * 1000.0 / 3
            total = 0.0
            d = math.hypot(dy, dx)
            for f in (1 / 6, 1 / 2, 5 / 6):
                px, py = x + f * dx * self.step, y + f * dy * self.step
                s = self.env.sample(t + total, px, py)
                h, sog = crab_heading(self.vessel, s, course)
                if (sog < 0.05 or self.vessel.hazard_rate(s, h) > self.hazard_max
                        or any(self.damaging(t + total, px + o * dy / d, py - o * dx / d) for o in (-2.5, 2.5))):
                    total = math.inf
                    break
                total += leg / sog
            self._dur[k] = total
        return self._dur[k]


def _leg(g: _Lattice, src, t0: float, goal, radius_km: float, t_end: float):
    """Earliest arrival from ``src`` at ``t0`` within ``radius_km`` of ``goal``."""
    best, pred, done, heap = {src: t0}, {}, set(), [(t0, src)]
    while heap:
        t, c = heapq.heappop(heap)
        if c in done:
            continue
        done.add(c)
        x, y = g.xy(c)
        if math.hypot(x - goal[0], y - goal[1]) <= max(radius_km, 0.6 * g.step):
            path = [c]
            while path[-1] in pred:
                path.append(pred[path[-1]])
            return [(p, best[p]) for p in path[::-1]]
        for m, (dy, dx) in enumerate(MOVES):
            n = (c[0] + dy, c[1] + dx)
            if not (0 <= n[0] < g.n and 0 <= n[1] < g.n) or n in done or not g.clear(c, m):
                continue
            a = t + g.duration(c, m, t)
            if a < best.get(n, math.inf) and a <= t_end:
                best[n], pred[n] = a, c
                heapq.heappush(heap, (a, n))
    return None


def best_path(env: Environment, base, checkpoints, start, limit_h: float, radius_km: float = 0.0,
              max_wait_h: float = 0.0, wait_step_h: float = 1.0, hazard_max: float = 0.02,
              margin_km: float = 1.5, vessel: Vessel | None = None) -> BestPath | None:
    """Fastest route from ``base`` through ``checkpoints`` (km, in order) on the true
    weather, leaving at ``start`` or up to ``max_wait_h`` later, that nowhere has more
    than ``hazard_max`` damage events per hour. None if there is none within ``limit_h``.

    The legs are searched one after the other, each for the earliest arrival."""
    g = _Lattice(env, vessel or Saildrone(), margin_km, hazard_max)
    t0 = env.seconds_since_start(start)
    t_end = min(t0 + limit_h * 3600.0, env.duration_s)
    best = None
    for w in np.arange(0.0, max_wait_h + 1e-9, wait_step_h):
        if best is not None and w >= best.total_h:
            break
        node, t, pts = g.node(*base), t0 + w * 3600.0, []
        for cp in checkpoints:
            leg = _leg(g, node, t, cp, radius_km, t_end)
            if leg is None:
                pts = None
                break
            pts += leg if not pts else leg[1:]
            node, t = leg[-1]
        if pts and (best is None or (t - t0) / 3600.0 < best.total_h - 1e-6):
            best = BestPath(np.array([g.xy(p) for p, _ in pts]),
                            np.array([(q - t0) / 3600.0 for _, q in pts]), float(w))
    return best


def informed_path(truth: Environment, belief: Environment, learn_h: float, base, checkpoints, start,
                  limit_h: float, radius_km: float = 0.0) -> BestPath | None:
    """The best path for someone who plans on ``belief`` (the forecast at departure) and
    learns the true weather ``learn_h`` hours later: from there either on to the (single)
    checkpoint, or back to harbour, wait, and out again, whichever arrives first."""
    p = best_path(belief, base, checkpoints, start, limit_h, radius_km)
    if p is None or p.total_h <= learn_h:
        return p
    g = _Lattice(truth, Saildrone(), 1.5, 0.02)
    t0 = truth.seconds_since_start(start)
    t_end = min(t0 + limit_h * 3600.0, truth.duration_s)
    i = int(np.searchsorted(p.hours, learn_h))                   # the first point after the news
    src, t, goal = g.node(*p.xy[i]), t0 + p.hours[i] * 3600.0, checkpoints[-1]
    head = [(g.node(*q), t0 + h * 3600.0) for q, h in zip(p.xy[:i], p.hours[:i])]
    best, hold = None, None
    on = _leg(g, src, t, goal, radius_km, t_end)
    if on:
        best = head + on
    back = _leg(g, src, t, base, 0.0, t_end)
    if back:
        t_home, worse = back[-1][1], 0
        for w in np.arange(0.0, (t_end - t_home) / 3600.0, 2.0):
            if hold and worse >= 2:                   # leaving even later no longer helps
                break
            leave = t_home + w * 3600.0
            if best is not None and leave >= best[-1][1]:
                break
            again = _leg(g, back[-1][0], leave, goal, radius_km, t_end)
            if again and (best is None or again[-1][1] < best[-1][1] - 1.0):
                best = head + back + again[1:]
                hold, worse = (len(head) + len(back) - 1, float((leave - t0) / 3600.0)), 0
            else:
                worse += 1
    if best is None:
        return None
    return BestPath(np.array([g.xy(n) for n, _ in best]), np.array([(q - t0) / 3600.0 for _, q in best]), 0.0, hold)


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
    fig.text(0.99, 0.004, envs[0].attribution, ha="right", fontsize=6, color=MUTED)

    def draw(h: float):
        for env, st, p, sim, img, gust, arrows, trail, boat, label, q in panels:
            t0 = env.seconds_since_start(st)            # a panel stops when its drone arrives
            t = min(t0 + h * 3600.0, sim.track[-1].t_s if sim else env.duration_s, env.duration_s)
            i0, i1, w = env._time_weights(t)

            def at(a, i0=i0, i1=i1, w=w):
                return a[i0] * (1 - w) + a[i1] * w

            img.set_data(at(env.wind_speed))
            rgba = np.zeros((*env.land.shape, 4))
            rgba[at(env.wind_gusts) > limit] = (0.863, 0.235, 0.239, 0.5)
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
        fig.savefig(save, dpi=110)
        plt.close(fig)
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
