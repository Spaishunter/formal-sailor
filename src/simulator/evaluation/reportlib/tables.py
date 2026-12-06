"""The LaTeX tables of the report: the run, the metric tables, and the review's headline,
ranks, configuration, history, safety, paired differences and best paths."""

from __future__ import annotations

import json
import math
from pathlib import Path

import polars as pl

from ..agents import POLICY
from ..metrics import REGISTRY
from .base import loads, result_key
from .latex import metric_head, num, prob, rank_marks, raw_latex, tabular, tex, vertical, wrapped
from .settings import describe_settings, setting_note


class TablesMixin:
    """Tables (``Report``; the data come from ``ReportBase``)."""

    def run_table(self) -> str:
        """The few facts at the start: git commit, version, planner, date, configuration."""
        r = self.run
        per = sum(len(m.episodes()) for m in self.cfg.maps)
        dirty = " (uncommitted changes)" if r["git"]["dirty"] else ""
        rows = [("Git commit", r["git"]["commit"][:10] + dirty), ("Version", r["version"]),
                ("Planner", f"{r['source']}, {'/'.join(Path(r['policy']).parts[-2:])}"),
                ("Date", r["date_utc"]),
                ("Configuration", f"{Path(r['config_path']).name}, preset {r.get('preset', 'all')}: "
                                  f"{len(self.cfg.maps)} maps, {len(self.agents)} policies, {per} episodes each")]
        return tabular(["Run", ""], [[tex(a), tex(b)] for a, b in rows], "ll")

    def details_table(self) -> str:
        r = self.run
        c = r["counts"]
        rows = [("Commit", r["git"]["commit"]), ("Config sha256", r["config_hash"]),
                ("Engine + planner code sha256", r["code_hash"]),
                ("Python / platform", f"{r['python']} / {r['platform']}"), ("Workers", r["workers"]),
                ("Report made", r.get("report_date_utc", r["date_utc"])),
                ("Stage times", ", ".join(f"{k} {v:.0f} s" for k, v in r["stage_s"].items())),
                ("Episodes", f"{c.get('ran', 0)} sailed, {c.get('cached', 0)} from the baseline cache, "
                             f"{c.get('errors', 0)} crashed")]
        return tabular(["Item", "Value"], [[tex(a), tex(b)] for a, b in rows], "ll")

    def maps_table(self) -> str:
        rows = []
        for m in self.cfg.maps:
            runs = m.episodes()
            st = sorted({s for s, _ in runs if s})
            rows.append([tex(m.id), tex(m.sha256[:16]), str(len(runs)), str(len({s for s, _ in runs})),
                         tex(f"{st[0][:10]} to {st[-1][:10]}" if st else "policy default"),
                         tex("scenario" if m.time_limit_h is None else f"{m.time_limit_h:.0f}")])
        return tabular(["Map", "sha256", "Runs", "Starts", "First and last start", "Limit [h]"], rows, "llrrlr")

    def _heads(self) -> list[str]:
        return [metric_head(n, arrow=True) for n in self.metrics]

    def _rows_of(self, map_id: str | None) -> pl.DataFrame:
        return self.summary if map_id is None else self.per_map.filter(pl.col("map") == map_id)

    def metric_table(self, map_id: str | None = None) -> str:
        """Means over the episodes (``map_id`` None = all maps): best value per
        column bold, second best underlined, by the values as shown."""
        df = self._rows_of(map_id)
        cols = []
        for name in self.metrics:
            d = {r["agent"]: r["mean"] for r in df.filter(pl.col("metric") == name).iter_rows(named=True)}
            vals = [self._num(name, d.get(a)) for a in self.agents]
            wrap = {"best": r"\textbf{%s}", "second": r"\underline{%s}", "": "%s"}
            cols.append([wrap[m] % v for v, m in zip(vals, rank_marks(vals, REGISTRY[name].higher_is_better))])
        rows = [[self.tlabel(a)] + [c[i] for c in cols] for i, a in enumerate(self.agents)]
        return tabular(["Policy"] + self._heads(), rows, rules=self._rules())

    def outcomes_table(self) -> str:
        n = {(r["agent"], r["outcome"]): r["len"]
             for r in self.episodes.group_by(["agent", "outcome"]).len().iter_rows(named=True)}
        kinds = sorted({o for _, o in n})
        return tabular(["Policy"] + [tex(k) for k in kinds],
                       [[self.tlabel(a)] + [str(n.get((a, k), 0)) for k in kinds] for a in self.agents])

    def episodes_table(self, per_table: int = 7) -> str:
        """Every episode, one row per (map, start, seed): outcome letter and hours."""
        eps = {(e["map"], e["start"], e["seed"], e["agent"]): e for e in self.episodes.to_dicts()}
        keys = sorted({k[:3] for k in eps})
        out = []
        for i in range(0, len(self.agents), per_table):
            ags = self.agents[i:i + per_table]
            head = " & ".join(["Map", "Start", "Seed"] + [tex(a) for a in ags]) + r" \\"
            body = []
            for mp, st, seed in keys:
                cells = []
                for a in ags:
                    e = eps.get((mp, st, seed, a))
                    cells.append("" if e is None else "error" if e["status"] == "error"
                                 else f"{tex(e['outcome'][:1].upper())} {e['hours']:.1f}")
                body.append(" & ".join([tex(mp), tex(st[:10]), str(seed)] + cells) + r" \\")
            out.append(raw_latex("{\\scriptsize\\setlength{\\tabcolsep}{4pt}\\begin{longtable}{@{}llr" + "r" * len(ags)
                                 + "@{}}\n\\toprule\n" + head + "\n\\midrule\\endhead\n\\bottomrule\\endfoot\n"
                                 + "\n".join(body) + "\n\\end{longtable}}"))
        return "\n".join(out)

    def worst_table(self, k: int, by: str) -> str:
        rows = []
        for e in self.worst(k, by):
            ev = loads(e["events"])
            rows.append([tex(e["map"]), tex(e["start"][:10]), str(e["seed"]),
                         tex(e["outcome"] + (f" ({e['lost_reason']})" if e["lost_reason"] else "")),
                         f"{e['k_final']}/{e['n_checkpoints']}", f"{e['hours']:.1f}", tex(ev[-1] if ev else "–")])
        return tabular(["Map", "Start", "Seed", "Outcome", "Checkpoints", "Hours", "Last event"], rows,
                       "llrlrrl") if rows else "No policy episodes to rank."

    def headline_table(self) -> str:
        """This policy, the best earlier policy and the best baseline over all maps: plain
        means, and the paired Δ time against this policy on the runs both finished."""
        names = ["success_rate", "loss_rate", "pred_loss", "time_to_goal", "states_per_window",
                 "edges_per_window", "build_s_per_window", "synth_s_per_window"]
        m = self.means(names)
        picks = [("this policy", POLICY), ("best earlier policy", self._best(self.earlier, m)),
                 ("best other policy now", self._best([a for a in self.current if a != POLICY], m)),
                 ("best baseline", self._best(self.baselines, m))]
        rows = []
        for role, a in picks:
            if a is None or a not in m:
                continue
            r = m[a]
            dt, n = self._dp(a, "time_to_goal") if a != POLICY else (float("nan"), 0)
            secs = r["build_s_per_window"] + r["synth_s_per_window"]
            rows.append([tex(role), self.tlabel(a), num(r["success_rate"]), num(r["loss_rate"]),
                         prob(r["pred_loss"]), num(r["time_to_goal"], 1),
                         "" if a == POLICY else ("–" if n == 0 else f"{dt:+.1f} ({n})"),
                         num(r["states_per_window"], big=True), num(r["edges_per_window"], big=True),
                         num(secs, 1), str(int(r["n"]))])
        head = ["", "Policy", "Success", "Loss", "Pred. loss", "Time [h]", r"$\Delta$ time [h] (pairs)",
                "States/window", "Edges/window", "s/window", "Episodes"]
        return tabular(head, rows, "ll" + "r" * (len(head) - 2))

    def rank_table(self) -> str:
        """Per map: this policy's success and time, its rank among every agent that sailed the
        map (success first, then time), and the best agent there."""
        m = self.means(["success_rate", "time_to_goal"], by_map=True)
        rows = []
        for spec in self.cfg.maps:
            here = {a: m[(a, spec.id)] for a in self.agents if (a, spec.id) in m}
            if POLICY not in here:
                continue
            order = sorted(here, key=lambda a: result_key(here[a]))
            rank = 1 + sum(result_key(here[a]) < result_key(here[POLICY]) for a in here)
            best = order[0]
            p = here[POLICY]
            rows.append([tex(spec.id), num(p["success_rate"]), num(p["time_to_goal"], 1),
                         f"{rank} of {len(here)}", self.tlabel(best),
                         num(here[best]["success_rate"]), num(here[best]["time_to_goal"], 1)])
        return tabular(["Map", "Success", "Time [h]", "Rank", "Best agent", "Its success", "Its time [h]"],
                       rows, "lrrrlrr")

    def settings_table(self) -> str:
        """Every policy of ours: where its folder is, the code it sailed with, the evaluation
        its episodes come from, and the settings laid over the maps' scenarios (only the keys
        any of them sets; – = the map scenario's value). What the settings mean comes from the
        planner of each folder (``source``)."""
        keys = sorted({k for a in self.own for k in (self.by_name[a].settings or {})})
        srcs = {a: self.source(a) for a in self.own}
        rows = []
        for a in self.own:
            ag = self.by_name[a]
            src = Path(ag.origin.eval).name if ag.is_earlier else "this run"
            st = ag.settings or {}
            rows.append([self.tlabel(a), wrapped(describe_settings(st, srcs[a]), 3.6), wrapped(ag.folder.name, 1.9),
                         tex(self.commit(a)), wrapped(src, 2.3)]
                        + [tex(json.dumps(st[k])) if k in st else "–" for k in keys])
        head = ["Policy", "What it is"] + [vertical(h) for h in ["Folder", "Commit", "Episodes from"]
                                           + [tex(k) for k in keys]]
        out = tabular(head, rows, "ll" + "lll" + "l" * len(keys), rules=(len(self.current),) if self.earlier else ())
        said = {k: next((n for a in self.own if (n := setting_note(k, srcs[a]))), "") for k in keys}
        notes = [f"- `{k}`: {said[k]}" if said[k] else f"- `{k}`" for k in keys]
        return out + ("\n\nThe settings:\n\n" + "\n".join(notes) + "\n" if notes else "")

    def history_table(self) -> str:
        """The earlier evaluations: what was absorbed, and what was left out and why."""
        h = self.history
        if not h:
            return "No earlier evaluations were looked at (`--no-history`, or a report from before them)."
        rows = [[tex(r["agent"]), tex(Path(r["eval"]).name), tex(r["commit"][:7] + ("+" if r.get("dirty") else "")),
                 tex(r.get("date", "")), str(r["episodes"]), str(len(r["maps"]))] for r in h.get("absorbed", [])]
        out = tabular(["Earlier policy", "Evaluation", "Commit", "Date", "Episodes", "Maps"], rows,
                      "llllrr") if rows else "No earlier policy matched the maps and runs of this evaluation.\n"
        skipped = [[tex(Path(r["folder"]).name), tex(r.get("agent", "")), tex(r["reason"])]
                   for r in h.get("skipped", [])]
        if skipped:
            out += "\n\nLeft out:\n" + tabular(["Evaluation", "Policy", "Reason"], skipped, "lll")
        return out

    def safety_table(self) -> str:
        """Our policies that plan: observed loss rate, the loss the plans predicted for the
        parts they executed, the bound δ, and how often the shield acted."""
        names = ["loss_rate", "pred_loss", "replans", "monitor_steps", "aborted_windows"]
        m = self.means(names)
        rows = []
        for a in self.own:
            if a not in m or not math.isfinite(m[a]["replans"]):
                continue
            r = m[a]
            rows.append([self.tlabel(a), num(r["loss_rate"]), prob(r["pred_loss"]),
                         tex(", ".join(f"{d:g}" for d in self._delta_of(a)) or "–"), num(r["replans"], 1),
                         num(r["monitor_steps"], 1), num(r["aborted_windows"], 2)])
        if not rows:
            return "No policy recorded plans (`plan_records`), so there are no predictions to compare.\n"
        return tabular(["Policy", "Loss (observed)", "Loss (predicted)", r"$\delta$", "Replans",
                        "Shield steps", "Aborted windows"], rows,
                       rules=(len([a for a in self.current if a in m]),) if self.earlier else ())

    def paired_table(self) -> str:
        """Every other agent against this policy, over all maps: the mean paired difference
        (agent - policy) on the same map, start and seed, and the number of pairs."""
        names = [n for n in ("time_to_goal", "path_length", "final_damage", "checkpoint_hits")
                 if not self.paired.filter(pl.col("metric") == n).is_empty()]
        rows = []
        for a in self.agents:
            if a == POLICY:
                continue
            cells = []
            for n in names:
                d, k = self._dp(a, n)
                cells.append("–" if k == 0 else f"{d:+.{2 if n == 'final_damage' else 1}f} ({k})")
            rows.append([self.tlabel(a)] + cells)
        heads = [metric_head(n) for n in names]
        return tabular(["Policy"] + [r"$\Delta$ " + h for h in heads], rows,
                       rules=tuple(i - 1 for i in self._rules() if i > 1))

    def paired_map_table(self, metric: str = "time_to_goal") -> str:
        """Agents x maps: the paired difference of ``metric`` against this policy (pairs)."""
        maps = [s.id for s in self.cfg.maps]
        rows = []
        for a in self.agents:
            if a == POLICY:
                continue
            cells = []
            for mp in maps:
                d, k = self._dp(a, metric, mp)
                cells.append("–" if k == 0 else f"{d:+.1f} ({k})")
            rows.append([self.tlabel(a)] + cells)
        return tabular(["Policy"] + [tex(mp) for mp in maps], rows,
                       rules=tuple(i - 1 for i in self._rules() if i > 1))

    def best_table(self) -> str:
        """The expected best path (true weather, ``mapgen.paths``) per test map and departure
        against this policy's mean time on that departure (its successes)."""
        if not self.bestpaths:
            return "No expected best paths (only the test and benchmark maps have them; `--no-best-paths`).\n"
        t = self.ep_metrics.filter((pl.col("agent") == POLICY) & (pl.col("outcome") == "success"))
        rows = []
        for spec in self.cfg.maps:
            for start, bp in sorted(self.bestpaths.get(spec.id, {}).items()):
                d = t.filter((pl.col("map") == spec.id) & (pl.col("start") == start))["time_to_goal"]
                mine = float(d.mean()) if d.len() else float("nan")
                best = bp.get("hours")
                ratio = mine / best if best and math.isfinite(mine) else float("nan")
                rows.append([tex(spec.id), tex(start[:13].replace("T", " ")),
                             "none fits" if best is None else num(best, 1),
                             num(bp.get("wait_h"), 1) if best is not None else "–",
                             num(mine, 1), f"{d.len()}", num(ratio, 2)])
        return tabular(["Map", "Departure", "Best path [h]", "of which waiting [h]", "Policy [h]",
                        "Successes", "Policy / best"], rows, "llrrrrr")
