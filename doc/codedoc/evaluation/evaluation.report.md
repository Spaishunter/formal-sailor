---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/report.py
---

# evaluation.report

Part of [evaluation](evaluation.md).

## Purpose

Stage 4: write the Quarto document of the review and render it to PDF with LaTeX.

## Public API

| Name | Meaning |
|---|---|
| `QuartoReport(cfg, folder)` | the report of the evaluation in an [EvalFolder](evaluation.folder.md) |
| `QuartoReport.write() -> Path` | `out/report/report.qmd` (rewritten every time) and the note files `out/report/notes/*.qmd` (each written once, never overwritten) |
| `QuartoReport.render(dest, log=print) -> Path` | `quarto render report.qmd --to pdf` with `QUARTO_PYTHON` = the running interpreter, then moves the PDF to `dest`; `ReportError` if quarto is missing or fails (full log in `report/render.log`) or `dest` cannot be written |

Title *Policy review: <policy folder>*, with the config's `report.title` as subtitle. Sections:

0. Run facts, then **Summary**: `notes/change.qmd` (what changed, the hypothesis), a *Verdict* box with `notes/verdict.qmd`, the headline table (this policy, the best earlier policy, the best other policy sailed now and the best baseline: success, loss, predicted loss, time, paired Δ time, states, edges and seconds per window) and the rank of this policy on each map.
1. **The configuration**: every policy of ours with its folder, commit, where its episodes come from, and the settings laid over the maps' scenarios.
2. **How does the policy behave?** Outcomes (bars for this policy and the 5 best other agents); safety (observed against predicted loss, δ, shield steps, aborted windows, and the calibration plot); efficiency (paired differences against this policy; time against the expected best path); then **map by map**: one page per map with its `description`, its metric table; then a page with every figure of the map (its own page geometry, 0.7 cm margins, `
ewgeometry` / `
estoregeometry` around the cell, so the maps can be large): a small row of path views ((a) the policy and the 5 best others on one mission, with the expected best path; (b) its top 5 episodes; (c) all of them, left out with one run per map) and the weather series (that mission at eight moments: the hazard, and under it the value map of the plan in force, with the path so far); then `notes/map-<map id>.qmd`.
3. **Compute cost.** A sentence naming the compute map (Melissa) and its parameters (`compute_params`), the compute table on that map (states, edges, rollouts, MB, build and synthesis seconds per window; device) with a line under it on what each column means, the map size table (`map_size_table`: grid, cell size, water cells, data and MDP step, window, against the policy's states, edges and seconds per window on each map), the cost-against-result plot, edges per window per map, `notes/compute.qmd`.
4. **How does it compare with the policies tested before?** The metric table over all maps, `notes/overview.qmd`, the success heatmap (agents × maps), the paired Δ time per map.
5. **How the policy works**: the plan timelines (Pr(mission), value, Pr(lost) per replan on each map's first run), then `notes/inside.qmd`: your own figures.
6. Appendix: run details and maps, the earlier evaluations (absorbed and left out), outcomes, distributions, the `worst_k` policy episodes by `worst_by`, crashed episodes, every episode, the resolved config.

Tables have the agents in rows, in three groups separated by rules: the policies sailed now (this policy first), the earlier policies, the baselines. The best value is bold, the second best underlined. Rates are decimals from 0 to 1. **No confidence intervals and no p-values** ([evaluation.stats](evaluation.stats.md) computes none).

## How it works

The document is generated, not a fixed template: the maps are known when it is written, so each gets its own heading and figure cell. The cells call [evaluation.reportlib](evaluation.reportlib.md) and print raw LaTeX tables (`output: asis`).

**Writing notes.** There is no separate notes section: each note appears in the section it is about (`change`, `verdict`, `overview`, `compute`, `inside`, `map-<map id>`). Edit them (Markdown and LaTeX), then rerun `eval-policy ... --skip-run`.

**Your own figures.** A note may hold Python cells (```` ```{python} ````): they run in the report's kernel, where `rep` is the evaluation ([evaluation.reportlib › data for your own figures](evaluation.reportlib.md#data-for-your-own-figures)) and `plt` is matplotlib. `notes/inside.qmd` starts with a commented example. A cell that raises stops the render (`render.log`). `report.qmd` includes them with `{{< include notes/... >}}`. A new file holds only a comment, so a section without notes prints nothing extra. Text written into `report.qmd` itself is lost at the next run.

## Gotchas

- Needs `quarto` on the PATH, a LaTeX installation (`quarto install tinytex`) and `jupyter` in the venv (`.[eval]`). If rendering fails, the metrics are already on disk: fix it and rerun with `--skip-run`.
- On Windows a PDF that is open in a viewer may be locked: `render` then fails with a `ReportError` and the new PDF stays in `report/report.pdf`. Close the viewer and rerun with `--skip-run`.
- `\fittable` (in the LaTeX header) shrinks a table that is wider than the page, so cells never wrap.

## Tests

`test_report_renders_to_pdf` (skipped without quarto): the PDF is in `--pdf-dir`, the section order, the notes included inside their sections, no intervals or p-values, the user's notes survive a regeneration, and a Python cell in `notes/inside.qmd` runs with `rep`.

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.cli](evaluation.cli.md)
