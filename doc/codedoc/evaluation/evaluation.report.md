---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/report.py
---

# evaluation.report

Part of [evaluation](evaluation.md).

## Purpose

Stage 4: write the Quarto document of the report and render it to PDF with Typst.

## Public API

| Name | Meaning |
|---|---|
| `write_qmd(out, cfg) -> Path` | `out/report/report.qmd` |
| `render(qmd, log=print) -> Path` | `quarto render report.qmd --to typst` with `QUARTO_PYTHON` = the running interpreter; `ReportError` if quarto is missing or fails (full log in `report/render.log`) |

Sections: Run (metadata), Summary (metric table, outcomes, paired tests), Per map (with each map's `description`), Routes (one figure per map), Distributions, Failures (the `worst_k` policy episodes by `worst_by`, failures first, each with outcome, last events and its route; then the crashed episodes), Appendix (resolved config).

## How it works

The document is generated, not a fixed template: maps and the worst episodes are known when it is written, so each gets its own heading and figure cell. The cells call [evaluation.reportlib](evaluation.reportlib.md) and print Markdown tables (`output: asis`).

Note space (`report.notes_space`):

- `after_section` (default): after every section a Typst block with a "Notes" label and ruled lines (`#notes-block()`, defined in a raw Typst block at the top; 7 lines).
- `margin`: a 6.5 cm right page margin (`margin: {left: 2cm, right: 6.5cm}`), content in the narrower column.

## Gotchas

- Needs `quarto` on the PATH and `jupyter` in the venv (`.[eval]`). If rendering fails, the metrics are already on disk: fix it and rerun with `--skip-run`.
- Typst: `*` and `_` in table cells are escaped (`md_escape`), otherwise they turn into emphasis.

## Tests

`test_report_renders_to_pdf` (skipped without quarto): the PDF exists and the six note blocks are in the document.

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.cli](evaluation.cli.md)
