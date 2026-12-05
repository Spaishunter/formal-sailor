"""Stage 4: the PDF report, a generated Quarto document rendered with LaTeX.

``QuartoReport.write`` writes ``report/report.qmd`` (run facts, overview, one
section per map, appendix) and, once, the note files ``report/notes/*.qmd`` that
the overview and the map sections include. ``QuartoReport.render`` then runs
``quarto render`` with the current Python as the Jupyter kernel and moves the PDF
to its final place. The cells call ``reportlib.Report``, which reads only the
output folder.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .config import EvalConfig
from .folder import EvalFolder
from .reportlib import Report

NOTES = """<!-- Your notes on: {section}. They appear at the end of that section. Markdown and
LaTeX both work. This file is written once and never overwritten: edit it, then rerun
`eval-policy ... --skip-run` to regenerate the report. -->
"""

CHANGE = """<!-- What changed in this policy and what you expect from it: written once, never
overwritten. Markdown and LaTeX both work; rerun `eval-policy ... --skip-run` after editing. -->
*What changed, and the hypothesis: to be written.*
"""

VERDICT = """<!-- Your verdict, shown in the box of the summary: written once, never overwritten. -->
*To be written after reading the review: what the change gains, what it costs, and whether it stays.*
"""

INSIDE = """<!-- Your own figures of how the policy works. Python cells run in the report's kernel,
where `rep` (simulator.evaluation.reportlib.Report) is the evaluation: rep.agent_table(),
rep.ep_metrics (one row per episode, every metric), rep.episodes (meta rows),
rep.trajectory(agent, map, start, seed), rep.windows(agent, map, start, seed) (one row per
replan: issue, pr_mis, pr_lost, value, states, edges, build_s, synth_s, ...),
rep.map_axes(map_id, ax) (land, base, checkpoints), rep.colors[agent]. For example (copy it
below this comment and write its fence as ```{python} to run it):

```python
#| fig-cap: "Edges of each window MDP of this policy's first run on two_gaps."
start, seed = rep.reference_mission("two_gaps")
w = rep.windows("policy", "two_gaps", start, seed)
fig, ax = plt.subplots(figsize=(4, 2.5))
ax.plot(range(w.height), w["edges"], "o-", color=rep.colors["policy"])
ax.set(xlabel="replan", ylabel="edges"); plt.show()
```
Written once, never overwritten; rerun `eval-policy ... --skip-run` after editing. -->
"""

# \fittable{...}: a table at its natural size, shrunk to the text width if it is wider
HEADER = r"""
        \usepackage{booktabs,longtable,graphicx}
        \newsavebox{\fitbox}
        \newcommand{\fittable}[1]{\sbox{\fitbox}{#1}\ifdim\wd\fitbox>\textwidth\resizebox{\textwidth}{!}{\usebox{\fitbox}}\else\usebox{\fitbox}\fi}
"""

ROUTE_CAPTION = (
    "{map}: (a) this policy and the 5 best others on one mission, (b) its top 5 episodes; the wind "
    "is shaded under (a) (at departure if it changes), the current under (b) (white: none). Below: hazard and plan value at eight moments, path so "
    "far in red, a yellow cross where the drone took damage.")


class ReportError(RuntimeError):
    """Quarto is missing or the render failed."""


class QuartoReport:
    """The report of the evaluation in ``folder``: ``write`` the ``.qmd``, then ``render`` it."""

    def __init__(self, cfg: EvalConfig, folder: EvalFolder):
        self.cfg, self.folder = cfg, folder
        self.qmd = folder.report_dir / "report.qmd"

    @staticmethod
    def _cell(code: str, label: str | None = None, asis: bool = False, caption: str | None = None) -> str:
        opts = [f"#| label: {label}"] if label else []
        if asis:
            opts.append("#| output: asis")
        if caption:
            opts.append(f"#| fig-cap: {json.dumps(caption)}")
        return "```{python}\n" + "\n".join(opts + [code.strip()]) + "\n```\n"

    def _notes(self, name: str, section: str) -> str:
        """The include of ``notes/<name>.qmd``; creates the file (only a comment) if missing."""
        f = self.qmd.parent / "notes" / f"{name}.qmd"
        if not f.exists():
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(NOTES.format(section=section), encoding="utf-8")
        return f"{{{{< include notes/{name}.qmd >}}}}\n"

    def _note_file(self, name: str, text: str) -> str:
        """Like ``_notes``, with ``text`` as the first content of a new file."""
        f = self.qmd.parent / "notes" / f"{name}.qmd"
        if not f.exists():
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
        return f"{{{{< include notes/{name}.qmd >}}}}\n"

    def write(self) -> Path:
        """Write ``report/report.qmd`` (always) and ``report/notes/*.qmd`` (only if missing)."""
        cell, cfg, r = self._cell, self.cfg, self.cfg.report
        self.qmd.parent.mkdir(parents=True, exist_ok=True)
        rep = Report(self.folder.root)
        policy = Path(rep.run.get("policy", "policy")).name
        head = f"""---
title: {json.dumps(f"Policy review: {policy}")}
subtitle: {json.dumps(r.title)}
author: {json.dumps(r.author or "")}
date: {json.dumps(rep.run["date_utc"][:10])}
format:
  pdf:
    papersize: a4
    geometry: margin=2cm
    fontsize: 10pt
    number-sections: true
    toc: false
    fig-pos: H
    fig-format: png
    fig-dpi: 180
    code-overflow: wrap
    include-in-header:
      text: |{HEADER.rstrip()}
jupyter: python3
execute:
  echo: false
  warning: false
---
"""
        groups = ("Tables list this policy and the configurations sailed with it first, then the earlier "
                  "policies absorbed from other evaluations (labelled with the commit they sailed with), "
                  "then the baselines; rules separate the groups. Rates run from 0 to 1; time counts "
                  "successful missions only.")
        s = [head, "<!-- Generated: rewritten by every eval-policy run. Put your notes in notes/*.qmd. -->\n",
             cell(f"""
import matplotlib.pyplot as plt
from simulator.evaluation.reportlib import Report
plt.rcParams.update({{"font.size": 8}})
rep = Report({json.dumps(str(self.folder.root.resolve()))})
""", "setup"),
             cell("print(rep.run_table())", asis=True),
             # --- 0. summary
             "# Summary\n",
             self._note_file("change", CHANGE),
             '::: {.callout-note title="Verdict"}\n' + self._note_file("verdict", VERDICT) + ":::\n",
             "This policy against the best earlier policy and the best baseline, over all maps. "
             "$\\Delta$ time is the mean difference (that agent minus this policy) over the runs both "
             "finished successfully, with the number of such pairs.\n",
             cell("print(rep.headline_table())", asis=True),
             "Map by map: this policy's rank among every agent that sailed the map (success first, then "
             "time) and the best agent there.\n",
             cell("print(rep.rank_table())", asis=True),
             # --- 1. configuration
             "# The configuration\n",
             "Every policy of ours, one row each: what it is in a few words, its folder, the code it sailed "
             "with, where its episodes come from, and the settings laid over each map's scenario "
             "(– = the scenario's own value). What each setting does is listed below the table.\n",
             cell("print(rep.settings_table())", asis=True),
             # --- 2. behaviour
             "\\newpage\n\n# How does the policy behave?\n\n" + groups + "\n",
             "## Outcomes\n",
             cell("fig = rep.outcome_bars(); plt.show()", "fig-outcomes",
                  caption="Share of each outcome over all maps, for this policy and the 5 best other agents (highest success rate, then shortest mean time; n = their episodes, which may cover fewer maps)."),
             "## Safety\n",
             "The loss the plans predicted for the parts of their windows they executed, "
             "$1 - \\prod (1 - \\Pr(\\text{lost}))$ over the replans, against the losses that happened; "
             "shield steps are MDP steps at which the runtime monitor overrode the mission policy.\n",
             cell("print(rep.safety_table())", asis=True),
             cell("fig = rep.calibration_plot(); plt.show()", "fig-calibration",
                  caption="Observed loss rate against the predicted loss, one point per policy and map. On the "
                          "diagonal the prediction is right; above the dashed line the loss bound is broken."),
             "## Efficiency\n",
             "Paired differences against this policy (that agent minus this policy) on the same map, "
             "departure and seed, over the pairs where both values exist (time: both succeeded).\n",
             cell("print(rep.paired_table())", asis=True),
             "Against the expected best path: the fastest safe route with the true weather "
             "(`mapgen.paths`), on the test and benchmark maps.\n",
             cell("print(rep.best_table())", asis=True),
             "\\newpage\n\n## Map by map\n"]
        for spec in cfg.maps:
            mp = json.dumps(spec.id)
            s += ["" if spec is cfg.maps[0] else "\\newpage\n", f"### {spec.id}\n",
                  (spec.description.replace("*", "\\*") + "\n") if spec.description else "",
                  cell(f"print(rep.metric_table({mp}))", asis=True),
                  # the figures get a page of their own with narrow margins, so the maps can be large
                  "```{=latex}\n\\newgeometry{margin=0.7cm}\n```\n",
                  cell(f"fig = rep.route_plot({mp}); plt.show()",
                       f"fig-route-{spec.id}".replace("_", "-").replace(".", "-"),
                       caption=ROUTE_CAPTION.format(map=spec.id)),
                  "```{=latex}\n\\restoregeometry\n```\n",
                  self._notes(f"map-{spec.id}", f"map {spec.id}")]
        s += [  # --- 3. compute
              "\\newpage\n\n# Compute cost\n",
              cell("print(rep.compute_params())", asis=True),
              "Only the policies that recorded their window MDPs there are listed.\n",
              cell("print(rep.compute_table())", asis=True),
              "- **States**: distinct states of one window MDP (cell, time step, damage, checkpoint progress).\n"
              "- **Edges**: its transitions with a nonzero probability, over all time steps.\n"
              "- **Rollouts**: simulated drone runs that estimated those transitions.\n"
              "- **MB**: memory of its transition matrices.\n"
              "- **Build [s]**: seconds to build it (the rollouts), recorded when it was built, also for a "
              "model later loaded from the cache.\n"
              "- **Synth [s]**: seconds to solve it: the synthesis of the plan.\n"
              "- **Device**: where the rollouts ran (CPU or GPU).\n",
              "Map by map, how large and how fine each map is against what this policy's window MDPs cost "
              "there: the grid (cells east by north), the cell size, the cells at sea, the time step of the "
              "map's weather data, the MDP step and the window length (the map's scenario with this policy's "
              "settings), the steps per window, then this policy's states, edges and seconds (build and "
              "synthesis) per window on that map.\n",
              cell("print(rep.map_size_table())", asis=True),
              cell("fig = rep.tradeoff_plot(); plt.show()", "fig-tradeoff",
                   caption="Cost against result for our policies: edges and seconds per window on the "
                           "compute map against the success rate and the mean time to the goal over all maps."),
              cell("fig = rep.compute_bars('edges_per_window'); plt.show()", "fig-compute-maps",
                   caption="Edges per window on each map (log scale)."),
              self._notes("compute", "compute"),
              # --- 4. comparison
              "\\newpage\n\n# How does it compare with the policies tested before?\n",
              "Means over every episode of all maps. **Bold**: best, \\underline{underlined}: second best. "
              "An earlier policy may lack maps or runs (–); its means cover the episodes it has.\n",
              cell("print(rep.metric_table())", asis=True),
              self._notes("overview", "the comparison"),
              cell("fig = rep.heatmap('success_rate'); plt.show()", "fig-heatmap",
                   caption="Success rate per agent and map, with the number of episodes."),
              "Paired difference of the time to the goal against this policy, per map (pairs).\n",
              cell("print(rep.paired_map_table('time_to_goal'))", asis=True),
              # --- 5. inside
              "\\newpage\n\n# How the policy works\n",
              cell("fig = rep.plan_timelines(); plt.show()", "fig-plans",
                   caption="The plans of this policy on each map's first run: Pr(mission) and the plan's value "
                           "per replan, and the window's Pr(lost) (right axis, log), against the hours since "
                           "departure."),
              self._note_file("inside", INSIDE),
              # --- appendix
              "\\appendix\n\n# Run details\n", cell("print(rep.details_table()); print(rep.maps_table())", asis=True),
              "# Earlier evaluations\n", cell("print(rep.history_table())", asis=True),
              "# Outcomes\n\nEpisodes per policy and outcome.\n", cell("print(rep.outcomes_table())", asis=True),
              "# Distributions\n", cell("fig = rep.distribution_plots(); plt.show()", "fig-dist", caption=(
                  "Every episode as a point with median and quartiles; rates as bars")),
              "# Worst policy episodes\n\n" + f"The {r.worst_k} worst by {r.worst_by.replace('_', ' ')}, failures first.\n",
              cell(f"print(rep.worst_table({r.worst_k}, {json.dumps(r.worst_by)}))", asis=True)]
        crashes = rep.crashes()
        if crashes:
            s += ["# Crashed episodes\n\nThese raised an exception and are left out of every metric.\n"]
            for c in crashes:
                last = c["error"].strip().splitlines()[-1] if c["error"] else ""
                s.append(f"- {c['agent']} on {c['map']}, start {c['start']}, seed {c['seed']}: `{last}`")
            s.append("")
        s += ["# Every episode\n\nFirst letter of the outcome (S success, L lost, T timeout, A aborted) and mission hours.\n",
              cell("print(rep.episodes_table())", asis=True),
              "# Resolved config\n",
              cell("print('```yaml'); print(rep.folder.config_file.read_text(encoding='utf-8')); print('```')",
                   asis=True)]
        self.qmd.write_text("\n".join(s), encoding="utf-8")
        return self.qmd

    def render(self, dest: Path, log=print) -> Path:
        """Render the written ``.qmd`` to PDF with Quarto (LaTeX) and move the PDF to
        ``dest``; returns ``dest``."""
        quarto = shutil.which("quarto")
        if quarto is None:
            raise ReportError("quarto is not installed (https://quarto.org); the metrics are in metrics/, "
                              "rerun with --skip-run once it is")
        qmd = self.qmd
        env = dict(os.environ, QUARTO_PYTHON=sys.executable)
        log(f"  quarto render {qmd.name} --to pdf")
        p = subprocess.run([quarto, "render", qmd.name, "--to", "pdf"], cwd=qmd.parent, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            (qmd.parent / "render.log").write_text(p.stdout + p.stderr, encoding="utf-8")
            tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-15:])
            raise ReportError(f"quarto render failed (full log: {qmd.parent / 'render.log'}):\n{tail}")
        pdf = qmd.with_suffix(".pdf")
        if not pdf.exists():
            raise ReportError(f"quarto finished but {pdf} is missing")
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(pdf, dest)
            pdf.unlink()
        except OSError as e:            # Windows: the old PDF is open in a viewer
            raise ReportError(f"cannot move {pdf} to {dest} (is it open in a PDF viewer?): {e}") from None
        return dest
