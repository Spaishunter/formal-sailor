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

# \fittable{...}: a table at its natural size, shrunk to the text width if it is wider
HEADER = r"""
        \usepackage{booktabs,longtable,graphicx}
        \newsavebox{\fitbox}
        \newcommand{\fittable}[1]{\sbox{\fitbox}{#1}\ifdim\wd\fitbox>\textwidth\resizebox{\textwidth}{!}{\usebox{\fitbox}}\else\usebox{\fitbox}\fi}
"""

ROUTE_CAPTION = (
    "Paths on {map}. (a) Every policy once, all on the same mission (first departure and seed). "
    "(b) The 5 best episodes of the evaluated policy. (c) All its episodes. (d) Damage hazard at "
    "the most hazardous hour while episodes were at sea, with the 10 track points where the policy "
    "was most exposed (at most one per episode and cell). (e) The states the evaluated policy's "
    "plans aimed for on the mission of (a): per cell the highest probability, over every replan and "
    "window step, that a plan put the drone there, with the track it sailed. Numbered circles: "
    "checkpoints in order.")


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

    def write(self) -> Path:
        """Write ``report/report.qmd`` (always) and ``report/notes/*.qmd`` (only if missing)."""
        cell, cfg, r = self._cell, self.cfg, self.cfg.report
        self.qmd.parent.mkdir(parents=True, exist_ok=True)
        rep = Report(self.folder.root)
        head = f"""---
title: {json.dumps(r.title)}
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
        s = [head, "<!-- Generated: rewritten by every eval-policy run. Put your notes in notes/*.qmd. -->\n",
             cell(f"""
import matplotlib.pyplot as plt
from simulator.evaluation.reportlib import Report
plt.rcParams.update({{"font.size": 8}})
rep = Report({json.dumps(str(self.folder.root.resolve()))})
""", "setup"),
             cell("print(rep.run_table())", asis=True),
             "# Overview\n",
             "Means over all episodes of all maps; our own policies are above the line, the baselines below. "
             "**Bold**: best, \\underline{underlined}: second best. Rates run from 0 to 1. "
             "Time counts successful missions only.\n",
             cell("print(rep.metric_table())", asis=True),
             self._notes("overview", "Overview"),
             "\\newpage\n\n# Maps\n"]
        for spec in cfg.maps:
            mp = json.dumps(spec.id)
            s += ["" if spec is cfg.maps[0] else "\\newpage\n", f"## {spec.id}\n",
                  (spec.description.replace("*", "\\*") + "\n") if spec.description else "",
                  cell(f"print(rep.metric_table({mp}))", asis=True),
                  cell(f"fig = rep.route_plot({mp}); plt.show()",
                       f"fig-route-{spec.id}".replace("_", "-").replace(".", "-"),
                       caption=ROUTE_CAPTION.format(map=spec.id)),
                  self._notes(f"map-{spec.id}", f"map {spec.id}")]
        s += ["\\appendix\n\n# Run details\n", cell("print(rep.details_table()); print(rep.maps_table())", asis=True),
              "# Outcomes\n\nEpisodes per policy and outcome.\n", cell("print(rep.outcomes_table())", asis=True),
              "# Confidence intervals\n\n0.95 intervals: Wilson for rates, bootstrap of the mean otherwise. They treat "
              "every episode as independent, which is too optimistic where seeds of one start give the same track.\n\n"
              "## All maps\n", cell("print(rep.interval_table())", asis=True)]
        for spec in cfg.maps:
            s += [f"## {spec.id}\n", cell(f"print(rep.interval_table({json.dumps(spec.id)}))", asis=True)]
        s += ["# Distributions\n", cell("fig = rep.distribution_plots(); plt.show()", "fig-dist", caption=(
                  "Every episode as a point with median and quartiles; rates with their 0.95 interval")),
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
