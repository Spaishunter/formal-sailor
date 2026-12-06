"""The review's charts that are not maps: outcome shares, predicted against observed loss,
agents x maps, the plans over a mission, the metric distributions."""

from __future__ import annotations

import math

import matplotlib.pyplot as plt
import numpy as np
import polars as pl

from ..agents import POLICY
from ..metrics import REGISTRY


class ChartsMixin:
    """Charts (``Report``)."""

    OUTCOME_COLORS = {"success": "#009E73", "lost": "#D55E00", "timeout": "#999999", "aborted": "#E69F00",
                      "home": "#56B4E9", "refused": "#CC79A7", "error": "#000000"}

    def outcome_bars(self, k: int = 5):
        """Share of each outcome over all maps, for the evaluated policy and the ``k`` best
        other agents (``best_others``)."""
        agents = [POLICY, *self.best_others(k)] if POLICY in self.agents else self.best_others(k)
        n = {(r["agent"], r["outcome"]): r["len"]
             for r in self.episodes.group_by(["agent", "outcome"]).len().iter_rows(named=True)}
        kinds = [k for k in self.OUTCOME_COLORS if any(o == k for a, o in n if a in agents)]
        kinds += sorted({o for a, o in n if a in agents} - set(kinds))
        fig, ax = plt.subplots(figsize=(6.4, 0.32 * len(agents) + 0.9))
        y = np.arange(len(agents))[::-1]
        left = np.zeros(len(agents))
        tot = np.array([sum(n.get((a, k), 0) for k in kinds) or 1 for a in agents], float)
        for k in kinds:
            v = np.array([n.get((a, k), 0) for a in agents], float) / tot
            ax.barh(y, v, left=left, color=self.OUTCOME_COLORS.get(k, "#777777"), label=k, height=0.7)
            left += v
        ax.set_yticks(y, [f"{self.label(a)} (n = {int(t)})" for a, t in zip(agents, tot)], fontsize=6.5)
        ax.set_xlim(0, 1)
        ax.set_xlabel("share of episodes", fontsize=7)
        ax.tick_params(axis="x", labelsize=7)
        ax.legend(ncol=len(kinds), fontsize=6.5, loc="lower center", bbox_to_anchor=(0.5, 1.0), frameon=False)
        fig.tight_layout()
        return self._bold(fig)

    def calibration_plot(self):
        """Observed loss rate against the loss the plans predicted, one point per policy of
        ours and map; the diagonal is a perfect prediction, the dashed line the bound δ."""
        m = self.means(["loss_rate", "pred_loss"], by_map=True)
        fig, ax = plt.subplots(figsize=(4.6, 3.8))
        top, shown = 0.0, []
        for a in self.own:
            pts = [(r["pred_loss"], r["loss_rate"]) for (ag, _), r in m.items()
                   if ag == a and math.isfinite(r["pred_loss"]) and math.isfinite(r["loss_rate"])]
            if not pts:
                continue
            x, y = np.array(pts).T
            ax.plot(x, y, "o", color=self.colors[a], ms=6 if a == POLICY else 4,
                    alpha=0.9 if a == POLICY else 0.55, label=self.label(a), zorder=4 if a == POLICY else 3)
            top = max(top, x.max(), y.max())
            shown.append(a)
        deltas = sorted({d for a in shown for d in self._delta_of(a)})
        top = max(top, *(deltas or [0.05])) * 1.15
        ax.plot([0, top], [0, top], color="0.4", lw=0.8)
        for d in deltas:
            ax.axhline(d, color="0.3", ls="--", lw=0.8)
            ax.text(top, d, f" δ = {d:g}", va="bottom", ha="right", fontsize=6.5, color="0.3")
        ax.set(xlim=(0, top), ylim=(0, top))
        ax.set_xlabel("predicted loss (executed parts of the plans)", fontsize=7)
        ax.set_ylabel("observed loss rate", fontsize=7)
        ax.tick_params(labelsize=7)
        if shown:
            ax.legend(fontsize=5.5, loc="upper left", frameon=False)
        else:
            ax.text(0.5, 0.5, "no policy recorded plans", transform=ax.transAxes, ha="center", fontsize=8)
        fig.tight_layout()
        return self._bold(fig)

    def heatmap(self, metric: str = "success_rate"):
        """Agents x maps: the mean of ``metric`` with the number of episodes."""
        m = self.means([metric], by_map=True)
        maps = [s.id for s in self.cfg.maps]
        grid = np.array([[m.get((a, mp), {}).get(metric, np.nan) for mp in maps] for a in self.agents])
        fig, ax = plt.subplots(figsize=(0.55 * len(maps) + 2.4, 0.3 * len(self.agents) + 1.4))
        hib = REGISTRY[metric].higher_is_better
        ax.imshow(grid, cmap="RdYlGn" if hib is not False else "RdYlGn_r", vmin=0 if REGISTRY[metric].binary else None,
                  vmax=1 if REGISTRY[metric].binary else None, aspect="auto")
        for i, a in enumerate(self.agents):
            for j, mp in enumerate(maps):
                r = m.get((a, mp))
                if r is None or not math.isfinite(r[metric]):
                    ax.text(j, i, "–", ha="center", va="center", fontsize=5.5, color="0.4")
                else:
                    ax.text(j, i, f"{r[metric]:.2f}\n({int(r['n'])})", ha="center", va="center", fontsize=4.8)
        ax.set_xticks(range(len(maps)), maps, rotation=40, ha="right", fontsize=6)
        ax.set_yticks(range(len(self.agents)), [self.label(a) for a in self.agents], fontsize=6)
        for r in self._rules():
            ax.axhline(r - 0.5, color="black", lw=1.2)
        fig.tight_layout()
        return self._bold(fig)

    def plan_timelines(self):
        """Per map, the evaluated policy's plans on the reference mission: Pr(mission) and the
        plan's value per replan (left axis) and Pr(lost) of the window (right, log), against
        the hours since departure; the title gives the outcome."""
        maps = [s.id for s in self.cfg.maps]
        cols = 3
        rows_n = math.ceil(len(maps) / cols)
        fig, axes = plt.subplots(rows_n, cols, figsize=(7.2, 1.9 * rows_n), squeeze=False)
        for ax, mp in zip(axes.flat, maps):
            ref = self.reference_mission(mp)
            w = None if ref is None else self.windows(POLICY, mp, *ref)
            ep = None if ref is None else self.episode(POLICY, mp, *ref)
            ax.set_title(f"{mp}: {ep['outcome'] if ep else 'no episode'}", fontsize=7, loc="left")
            ax.tick_params(labelsize=6)
            if w is None or w.is_empty() or ep is None:
                ax.text(0.5, 0.5, "no plans recorded", transform=ax.transAxes, ha="center", fontsize=6, color="0.4")
                continue
            dep = np.datetime64(ep["departure"])
            h = np.array([(np.datetime64(t) - dep) / np.timedelta64(1, "h") for t in w["issue"].to_list()], float)
            end = max(float(ep["hours"] or 0.0), h[-1])

            def steps(a, y, **kw):      # each plan holds until the next replan or the end; a dot per replan
                y = np.asarray(y, float)
                a.step(np.append(h, end), np.append(y, y[-1]), where="post", **kw)
                a.plot(h, y, "o", ms=2, color=kw["color"])
            steps(ax, w["pr_mis"].to_numpy(), color="#0072B2", lw=1.2)
            steps(ax, w["value"].to_numpy(), color="#009E73", lw=1.0, ls="--")
            ax.set_ylim(0, 1.05)
            ax2 = ax.twinx()
            steps(ax2, np.clip(w["pr_lost"].to_numpy().astype(float), 1e-9, 1), color="#D55E00", lw=1.0)
            ax2.set_yscale("log")
            ax2.set_ylim(1e-9, 1)
            ax2.tick_params(labelsize=5)
            if w["aborted"].any():
                ax.axvline(h[int(np.argmax(w["aborted"].to_numpy()))], color="black", lw=0.8, ls=":")
            ax.axvline(ep["hours"], color="0.5", lw=0.8)
        for ax in list(axes.flat)[len(maps):]:
            ax.axis("off")
        hs = [plt.Line2D([], [], color=c, ls=s, lw=1.2, label=t) for c, s, t in
              (("#0072B2", "-", "Pr(mission) of the window"), ("#009E73", "--", "plan value"),
               ("#D55E00", "-", "Pr(lost) of the window (right, log)"), ("0.5", "-", "end of the mission"),
               ("black", ":", "abort"))]
        fig.legend(handles=hs, loc="lower center", ncol=3, fontsize=6, frameon=False)
        fig.supxlabel("hours since departure", fontsize=7, y=0.045)
        fig.tight_layout(rect=(0, 0.07, 1, 1))
        return self._bold(fig)

    def distribution_plots(self):
        """One panel per metric: box plot with the episodes as points for
        continuous metrics, the rate as a bar for 0/1 metrics."""
        n = len(self.metrics)
        cols = 2 if n > 1 else 1
        rows = math.ceil(n / cols)
        fig, axes = plt.subplots(rows, cols, figsize=(6.4, 2.3 * rows), squeeze=False)
        rng = np.random.default_rng(0)
        x = np.arange(len(self.agents))
        for ax, name in zip(axes.flat, self.metrics):
            m = REGISTRY[name]
            if m.binary:
                s = {r["agent"]: r for r in self.summary.filter(pl.col("metric") == name).iter_rows(named=True)}
                mean = np.array([s[a]["mean"] if a in s else np.nan for a in self.agents])
                ax.bar(x, mean, color=[self.colors[a] for a in self.agents], width=0.6)
                ax.set_ylim(0, 1.05)
            else:
                data = [self.ep_metrics.filter(pl.col("agent") == a)[name].drop_nans().drop_nulls().to_numpy()
                        for a in self.agents]
                keep = [i for i, d in enumerate(data) if d.size]
                if keep:
                    bp = ax.boxplot([data[i] for i in keep], positions=x[keep], widths=0.55,
                                    patch_artist=True, showfliers=False)
                    for i, patch in zip(keep, bp["boxes"]):
                        patch.set(facecolor=self.colors[self.agents[i]], alpha=0.35)
                    for i in keep:
                        ax.plot(x[i] + rng.uniform(-0.15, 0.15, data[i].size), data[i], ".",
                                color=self.colors[self.agents[i]], ms=3)
                ax.set_ylabel(m.unit)
            ax.set_title(name, fontsize=9)
            ax.set_xticks(x, self.agents, rotation=40, ha="right", fontsize=6)
            ax.tick_params(axis="y", labelsize=7)
            ax.grid(axis="y", lw=0.4, alpha=0.5)
        for ax in list(axes.flat)[n:]:
            ax.axis("off")
        fig.tight_layout()
        return self._bold(fig)
