"""Stage 4: the PDF report, a generated Quarto document rendered with Typst.

``write_qmd`` writes ``report/report.qmd`` (one cell per table and figure;
sections, maps and worst episodes are known when it is written), then
``render`` runs ``quarto render`` with the current Python as the Jupyter kernel.
The cells call ``reportlib.Report``, which reads only the output folder.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .config import EvalConfig
from .reportlib import Report

NOTES_LINES = 7

PREAMBLE = r"""
```{=typst}
#show table: set text(size: 7.5pt)
#show figure.caption: set text(size: 8pt)
#let notes-block(n: %(lines)d) = block(breakable: false, width: 100%%, above: 1.2em, below: 1.6em,
  stroke: (left: 0.6pt + luma(150)), inset: (left: 8pt, top: 4pt, bottom: 2pt))[
  #text(size: 7.5pt, fill: luma(110), weight: "bold")[Notes]
  #for i in range(n) { v(0.62cm); line(length: 100%%, stroke: 0.35pt + luma(175)) }
]
```
"""


class ReportError(RuntimeError):
    """Quarto is missing or the render failed."""


def _cell(code: str, label: str | None = None, asis: bool = False, fig: tuple | None = None) -> str:
    opts = []
    if label:
        opts.append(f"#| label: {label}")
    if asis:
        opts.append("#| output: asis")
    if fig:
        opts.append(f"#| fig-cap: {json.dumps(fig[0])}")
    return "```{python}\n" + "\n".join(opts + [code.strip()]) + "\n```\n"


def write_qmd(out: Path, cfg: EvalConfig) -> Path:
    rep = Report(out)
    r = cfg.report
    after = r.notes_space == "after_section"
    notes = "\n```{=typst}\n#notes-block()\n```\n" if after else ""
    margin = ("margin:\n      left: 2cm\n      right: 6.5cm\n      y: 2cm" if not after
              else "margin:\n      x: 2cm\n      y: 2cm")
    head = f"""---
title: {json.dumps(r.title)}
author: {json.dumps(r.author or "")}
date: {json.dumps(rep.run["date_utc"][:10])}
format:
  typst:
    papersize: a4
    {margin}
    fontsize: 10pt
    section-numbering: "1.1"
    toc: false
    fig-format: png
    fig-dpi: 160
jupyter: python3
execute:
  echo: false
  warning: false
---
"""
    s = [head, PREAMBLE % {"lines": NOTES_LINES},
         _cell(f"""
import json, matplotlib.pyplot as plt
from IPython.display import display
from simulator.evaluation.reportlib import Report
plt.rcParams.update({{"figure.dpi": 160, "font.size": 8}})
rep = Report({json.dumps(str(out.resolve()))})
""", "setup")]

    s += ["# Run\n", _cell("print(rep.metadata())", asis=True), notes]

    s += ["# Summary\n",
          "Mean over episodes with the 95 % interval in brackets (Wilson for rates, bootstrap of the "
          "mean otherwise); the best value per metric is bold. Markers compare each baseline with the "
          "policy on the same (map, start, seed): \\* p < 0.05, \\*\\* p < 0.01 (McNemar for rates, "
          "Wilcoxon signed-rank otherwise). Metrics without a direction (e.g. path length) have no best value.\n",
          _cell("print(rep.summary_table())", asis=True),
          "\n**Outcomes** (episodes per agent):\n\n", _cell("print(rep.outcomes_table())", asis=True),
          "\n**Paired tests:**\n\n", _cell("print(rep.tests_table())", asis=True), notes]

    s += ["# Per map\n"]
    for spec in cfg.maps:
        mp = spec.id
        s += [f"## {mp}\n", (spec.description.replace("*", "\\*") + "\n\n") if spec.description else "",
              _cell(f"print(dict(rep.per_map_tables())[{json.dumps(mp)}])", asis=True)]
    s.append(notes)

    s += ["# Routes\n", "Every episode of every agent; the policy is drawn on top. Numbered circles are "
          "the checkpoints in order, the black square the base; a cross marks where a drone was lost.\n"]
    for mp in [m.id for m in cfg.maps]:
        s += [f"## {mp}\n",
              _cell(f"fig = rep.route_plot({json.dumps(mp)}); plt.show()", f"fig-route-{mp}".replace("_", "-").replace(".", "-"),
                    fig=(f"Routes on {mp}",))]
    s.append(notes)

    s += ["# Distributions\n",
          "Continuous metrics: box plots (median, quartiles) with every episode as a point. Rates: the "
          "share of episodes with its 95 % Wilson interval.\n",
          _cell("fig = rep.distribution_plots(); plt.show()", "fig-dist", fig=("Metric distributions",)),
          notes]

    s += ["# Failures\n"]
    worst = rep.worst(r.worst_k, r.worst_by)
    if not worst:
        s.append("No policy episodes to rank.\n")
    for i, e in enumerate(worst, 1):
        title = f"{e['map']}, start {e['start']}, seed {e['seed']}"
        reason = e["outcome"] + (f" ({e['lost_reason']})" if e["lost_reason"] else "")
        events = json.loads(e["events"]) if isinstance(e["events"], str) else e["events"]
        s += [f"## {i}. {title}\n",
              f"Outcome: **{reason}**; {r.worst_by} = {e['rank_value']:.3g}; "
              f"checkpoints {e['k_final']}/{e['n_checkpoints']}; {e['hours']:.1f} h.\n\n"]
        if events:
            s.append("Last events: " + "; ".join(str(x).replace("*", "\\*") for x in events) + "\n\n")
        s.append(_cell(
            f"ep = [e for e in rep.episodes.to_dicts() if e['agent'] == 'policy' and e['map'] == "
            f"{json.dumps(e['map'])} and e['start'] == {json.dumps(e['start'])} and e['seed'] == {e['seed']}]\n"
            f"fig = rep.route_plot({json.dumps(e['map'])}, ep, size=(4.6, 4.1)); plt.show()",
            f"fig-worst-{i}", fig=(f"Policy route, {title}",)))
    crashes = rep.crashes()
    if crashes:
        s += ["## Crashed episodes\n",
              "These episodes raised an exception and are left out of every metric.\n\n"]
        for c in crashes:
            last = c["error"].strip().splitlines()[-1] if c["error"] else ""
            s.append(f"- {c['agent']} on {c['map']}, start {c['start']}, seed {c['seed']}: `{last}`\n")
    s.append(notes)

    s += ["# Appendix: resolved config {.unnumbered}\n",
          _cell("print('```yaml'); print(open(rep.out / 'config.resolved.yaml').read()); print('```')",
                asis=True)]
    f = out / "report" / "report.qmd"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(s), encoding="utf-8")
    return f


def render(qmd: Path, log=print) -> Path:
    """Render ``qmd`` to PDF with Quarto (Typst); returns the PDF path."""
    quarto = shutil.which("quarto")
    if quarto is None:
        raise ReportError("quarto is not installed (https://quarto.org); the metrics are in metrics/, "
                          "rerun with --skip-run once it is")
    env = dict(os.environ, QUARTO_PYTHON=sys.executable)
    log(f"  quarto render {qmd.name} --to typst")
    p = subprocess.run([quarto, "render", qmd.name, "--to", "typst"], cwd=qmd.parent, env=env,
                       capture_output=True, text=True)
    if p.returncode != 0:
        (qmd.parent / "render.log").write_text(p.stdout + p.stderr, encoding="utf-8")
        tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-15:])
        raise ReportError(f"quarto render failed (full log: {qmd.parent / 'render.log'}):\n{tail}")
    pdf = qmd.with_suffix(".pdf")
    if not pdf.exists():
        raise ReportError(f"quarto finished but {pdf} is missing")
    return pdf
