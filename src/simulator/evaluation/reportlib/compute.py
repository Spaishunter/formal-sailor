"""What the policies' window MDPs cost: the compute map and its parameters, the compute and
map-size tables, cost against result, cost per map. The window MDPs' shape comes from what the
plans recorded (``ReportBase.plan_shape``), never from a planner's scenario defaults."""

from __future__ import annotations

import math

import matplotlib.pyplot as plt
import numpy as np

from ...engine.environment import Environment
from ..agents import POLICY
from .latex import HEADS, num, tabular, tex


class ComputeMixin:
    """Compute costs (``Report``)."""

    def compute_map(self) -> str:
        """The map of the compute costs: the one with the most cells at sea."""
        return max((s.id for s in self.cfg.maps), key=lambda i: int((~self.env(i).land).sum()))

    @staticmethod
    def _data_step_h(env: Environment) -> float:
        """Hours between the map's time steps (NaN with a single step)."""
        return float(np.diff(env.t_s[:2])[0] / 3600) if env.t_s.size > 1 else float("nan")

    def compute_params(self) -> str:
        """One sentence (markdown) on the map and the window MDPs the compute costs are measured
        with (as this policy's plans recorded them, ``plan_shape``)."""
        mid = self.compute_map()
        env = self.env(mid)
        where = (f"All costs are measured on the map **{mid}**: {env.x_km.size} × {env.y_km.size} cells of "
                 f"{env.cell_km:g} km ({int((~env.land).sum()):,} at sea), weather data every "
                 f"{self._data_step_h(env):g} h")
        sh = self.plan_shape(POLICY, mid)
        if not sh:
            return where + "; this policy recorded no window MDPs there."
        side, est = sh.get("samples_side"), sh.get("est_dt_s")
        return (where + f"; this policy plans with an MDP step of {sh['step_hours']:g} h, a "
                f"{sh['window_h'] / 24:g}-day window ({sh['window_steps']} steps), {sh['n_headings']} headings, "
                + (f"{side} × {side} rollouts per cell" if side else "rollouts per cell")
                + (f" with an engine step of {est:g} s" if est else "")
                + f", on {self.devices(POLICY) or 'not recorded'}. Means over its window MDPs there.")

    def compute_table(self) -> str:
        """What each policy's window MDPs cost on the compute map (``compute_map``), means over
        its windows there; only the policies that recorded them."""
        names = ["states_per_window", "edges_per_window", "rollouts_per_window", "matrix_mb",
                 "build_s_per_window", "synth_s_per_window"]
        mid = self.compute_map()
        m = self.means(names, by_map=True)
        rows, groups = [], []
        for a in self.agents:
            r = m.get((a, mid))
            if r is None or not math.isfinite(r["states_per_window"]):
                continue
            groups.append(self.by_name[a].group)
            rows.append([self.tlabel(a), num(r["states_per_window"], big=True),
                         num(r["edges_per_window"], big=True), num(r["rollouts_per_window"], big=True),
                         num(r["matrix_mb"], 1), num(r["build_s_per_window"], 1),
                         num(r["synth_s_per_window"], 3), tex(self.devices(a))])
        if not rows:
            return f"No policy recorded its window MDPs on {tex(mid)}.\n"
        rules = tuple(i for i in range(1, len(groups)) if groups[i] != groups[i - 1])
        return tabular(["Policy", "States", "Edges", "Rollouts", "MB", "Build [s]", "Synth [s]", "Device"], rows,
                       "lrrrrrrl", rules=rules)

    def map_size_table(self) -> str:
        """Per map, its resolution and size against what this policy's window MDPs cost there:
        grid (x by y cells), cell size, water cells, the map's time step, the MDP step, the
        window and its steps (as the plans recorded them, ``plan_shape``; – without), then the
        policy's states, edges and seconds per window on that map."""
        m = self.means(["states_per_window", "edges_per_window", "build_s_per_window", "synth_s_per_window"],
                       by_map=True)
        rows = []
        for spec in self.cfg.maps:
            env = self.env(spec.id)
            sh = self.plan_shape(POLICY, spec.id)
            r = m.get((POLICY, spec.id), {})
            get = lambda k: r.get(k, float("nan"))  # noqa: E731
            rows.append([tex(spec.id), f"{env.x_km.size} $\\times$ {env.y_km.size}", f"{env.cell_km:g}",
                         num(float((~env.land).sum()), big=True), f"{self._data_step_h(env):g}"]
                        + ([f"{sh['step_hours']:g}", f"{sh['window_h'] / 24:g}", str(sh["window_steps"])]
                           if sh else ["–"] * 3)
                        + [num(get("states_per_window"), big=True), num(get("edges_per_window"), big=True),
                           num(get("build_s_per_window") + get("synth_s_per_window"), 1)])
        return tabular(["Map", "Grid", "Cell [km]", "Water cells", "Data step [h]", "MDP step [h]", "Window [d]",
                        "Steps", "States", "Edges", "s/window"], rows, "lrrrrrrrrrr")

    def tradeoff_plot(self):
        """Cost against result for our policies: edges per window against the success rate,
        and seconds per window (build + synthesis) against the mean time; the costs on the
        compute map (``compute_map``), the results over all maps."""
        res = self.means(["success_rate", "time_to_goal"])
        cost = self.means(["edges_per_window", "build_s_per_window", "synth_s_per_window"], by_map=True)
        mid = self.compute_map()
        fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.2))
        for a in self.own:
            c = cost.get((a, mid))
            if a not in res or c is None or not math.isfinite(c["edges_per_window"]):
                continue
            r = {**res[a], **c}
            secs = r["build_s_per_window"] + r["synth_s_per_window"]
            for ax, x, y in ((axes[0], r["edges_per_window"], r["success_rate"]), (axes[1], secs, r["time_to_goal"])):
                if not (math.isfinite(x) and math.isfinite(y)):
                    continue
                ax.plot(x, y, "o", color=self.colors[a], ms=7 if a == POLICY else 5,
                        mec="black" if a == POLICY else "none")
                ax.annotate(self.label(a), (x, y), textcoords="offset points", xytext=(4, 3), fontsize=5.5)
        for ax, xl, yl in ((axes[0], f"edges per window on {mid}", "success rate (all maps)"),
                           (axes[1], f"seconds per window on {mid} (build + synthesis)",
                            "mean time to goal [h] (all maps)")):
            ax.set_xscale("log")
            ax.set_xlabel(xl, fontsize=7)
            ax.set_ylabel(yl, fontsize=7)
            ax.tick_params(labelsize=7)
            ax.grid(alpha=0.3, lw=0.4)
        fig.tight_layout()
        return self._bold(fig)

    def compute_bars(self, metric: str = "edges_per_window"):
        """``metric`` per map for each policy of ours (log scale): how the cost grows with the map."""
        m = self.means([metric], by_map=True)
        agents = [a for a in self.own if any(math.isfinite(r[metric]) for (ag, _), r in m.items() if ag == a)]
        maps = [s.id for s in self.cfg.maps]
        fig, ax = plt.subplots(figsize=(7.2, 3.0))
        if not agents:
            ax.text(0.5, 0.5, "no policy recorded its window MDPs", transform=ax.transAxes, ha="center")
            ax.axis("off")
            return self._bold(fig)
        w = 0.8 / len(agents)
        x = np.arange(len(maps))
        for i, a in enumerate(agents):
            v = [m.get((a, mp), {}).get(metric, np.nan) for mp in maps]
            ax.bar(x - 0.4 + (i + 0.5) * w, v, w, color=self.colors[a], label=self.label(a))
        ax.set_yscale("log")
        ax.set_xticks(x, maps, rotation=35, ha="right", fontsize=6.5)
        ax.set_ylabel(HEADS.get(metric, metric.replace("_", " ")), fontsize=7)
        ax.tick_params(axis="y", labelsize=7)
        ax.grid(axis="y", alpha=0.3, lw=0.4)
        ax.legend(fontsize=5.5, ncol=2, frameon=False)
        fig.tight_layout()
        return self._bold(fig)
