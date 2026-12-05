---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/report.py
---

# evaluation.report

Part of [evaluation](evaluation.md).

## Purpose

Stage 4: write the Quarto document of the report and render it to PDF with LaTeX.

## Public API

| Name | Meaning |
|---|---|
| `QuartoReport(cfg, folder)` | the report of the evaluation in an [EvalFolder](evaluation.folder.md) |
| `QuartoReport.write() -> Path` | `out/report/report.qmd` (rewritten every time) and `out/report/notes/overview.qmd`, `notes/map-<map id>.qmd` (each written once, never overwritten) |
| `QuartoReport.render(dest, log=print) -> Path` | `quarto render report.qmd --to pdf` with `QUARTO_PYTHON` = the running interpreter, then moves the PDF to `dest`; `ReportError` if quarto is missing or fails (full log in `report/render.log`) or `dest` cannot be written |

Sections:

1. Run facts: git commit, version, planner, date, configuration.
2. **Overview**: the metrics over all maps, then your notes from `notes/overview.qmd`.
3. **Maps**: one page per map with its `description`, its metric table and five views of the paths (every policy on one mission, the top 5 and all episodes of the evaluated policy, the hazard at its worst with the policy's most exposed points, the states the policy's plans aimed for with the track it sailed), then your notes from `notes/map-<map id>.qmd`.
4. Appendix: run details and maps, outcomes, confidence intervals, distributions, the `worst_k` policy episodes by `worst_by`, crashed episodes, every episode, the resolved config.

Tables have the policies in rows and the metrics in columns, one line per policy. The best value is bold, the second best underlined. Rates are decimals from 0 to 1. Paired tests are not in the report; [evaluation.stats](evaluation.stats.md) still writes their p-values to `metrics/*.parquet`.

## How it works

The document is generated, not a fixed template: the maps are known when it is written, so each gets its own heading and figure cell. The cells call [evaluation.reportlib](evaluation.reportlib.md) and print raw LaTeX tables (`output: asis`).

**Writing notes.** There is no separate notes section: each note appears at the end of the section it is about. Edit `report/notes/overview.qmd` or `report/notes/map-<map id>.qmd` (Markdown and LaTeX), then rerun `eval-policy ... --skip-run`. `report.qmd` includes them with `{{< include notes/... >}}`. A new file holds only a comment, so a section without notes prints nothing extra. Text written into `report.qmd` itself is lost at the next run.

## Gotchas

- Needs `quarto` on the PATH, a LaTeX installation (`quarto install tinytex`) and `jupyter` in the venv (`.[eval]`). If rendering fails, the metrics are already on disk: fix it and rerun with `--skip-run`.
- On Windows a PDF that is open in a viewer may be locked: `render` then fails with a `ReportError` and the new PDF stays in `report/report.pdf`. Close the viewer and rerun with `--skip-run`.
- `\fittable` (in the LaTeX header) shrinks a table that is wider than the page, so cells never wrap.

## Tests

`test_report_renders_to_pdf` (skipped without quarto): the PDF is in `--pdf-dir`, the section order, the notes included inside their sections, no paired tests, and the user's notes survive a regeneration.

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.cli](evaluation.cli.md)
