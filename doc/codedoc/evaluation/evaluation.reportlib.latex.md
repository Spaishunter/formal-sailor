---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib/latex.py
---

# evaluation.reportlib.latex

Part of [evaluation.reportlib](evaluation.reportlib.md).

## Purpose

LaTeX for the report's `output: asis` cells: escaping, booktabs tables, cell layouts, number formats and the best / second-best marks.

## Public API

| Name | Returns |
|---|---|
| `tex(s)` | plain text escaped for LaTeX |
| `raw_latex(body)` | a raw LaTeX block |
| `tabular(head, rows, align=None, rules=())` | a booktabs table of ready cells, shrunk to the text width if wider (`\fittable`, from the report's header); `rules`: rows with a thin rule above |
| `wrapped(text, width_cm)`, `vertical(head)` | escaped text in a cell that wraps (also after `_` and `-`); a head written bottom to top |
| `rank_marks(values, higher_is_better)` | `"best"`, `"second"` or `""` per shown value; equal values share their mark; with only two different values the worse one is not marked |
| `num(x, digits=2, big=False)`, `prob(x)` | a number for a table ("–" for None or NaN; `big`: whole number with thin thousands separators); a small probability (three decimals, `<0.001` below) |
| `metric_head(name, arrow=False)`, `HEADS` | a metric's column head: short name (`HEADS`), unit, and with `arrow` which way is better |

## How it works

Plain functions, no state; the tables of [evaluation.reportlib.tables](evaluation.reportlib.tables.md) and [evaluation.reportlib.compute](evaluation.reportlib.compute.md) use them.

## Gotchas

- `tabular` expects cells that are already LaTeX: escape text with `tex` first.

## Tests

`test_table_marks_best_and_second` (`tests/test_evaluation.py`).

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.report](evaluation.report.md)
