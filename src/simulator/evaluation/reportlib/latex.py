"""LaTeX for the report's ``output: asis`` cells: escaping, booktabs tables, cell layouts,
number formats and the best / second-best marks."""

from __future__ import annotations

import math

from ..metrics import REGISTRY

#: short column heads of the built-in metrics; others use their name
HEADS = {"success_rate": "Success", "loss_rate": "Loss", "time_to_goal": "Time", "path_length": "Path",
         "checkpoint_hits": "Checkpoints", "final_damage": "Damage", "mean_sog": "Speed",
         "nogo_time": "No-go"}


_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
        "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def tex(s: object) -> str:
    """Plain text, escaped for LaTeX."""
    return "".join(_TEX.get(c, c) for c in str(s))


def raw_latex(body: str) -> str:
    """A raw LaTeX block for an ``output: asis`` cell."""
    return "\n```{=latex}\n" + body + "\n```\n"


def tabular(head: list[str], rows: list[list[str]], align: str | None = None,
            rules: tuple[int, ...] = ()) -> str:
    """A booktabs table of ready LaTeX cells, one line per row, shrunk to the
    text width if it is wider (``\\fittable``, defined in the report's header).
    ``rules``: row indices with a thin rule above them."""
    lines = [" & ".join(head) + r" \\"]
    lines.append(r"\midrule")
    for i, r in enumerate(rows):
        if i in rules:
            lines.append(r"\midrule")
        lines.append(" & ".join(r) + r" \\")
    al = align or "l" + "r" * (len(head) - 1)
    return raw_latex("\\begin{center}\\small\\fittable{\\begin{tabular}{@{}" + al + "@{}}\n\\toprule\n"
                     + "\n".join(lines) + "\n\\bottomrule\n\\end{tabular}}\\end{center}")


def wrapped(text: str, width_cm: float) -> str:
    """Escaped text in a cell ``width_cm`` wide that wraps onto more lines (also after
    _ and - in long names)."""
    t = tex(text).replace(r"\_", r"\_\allowbreak{}").replace("-", r"-\allowbreak{}")
    return rf"\parbox[t]{{{width_cm}cm}}{{\raggedright {t}}}"


def vertical(head: str) -> str:
    """A table head written bottom to top, for narrow columns under long names."""
    return r"\rotatebox{90}{" + head + "}"


def rank_marks(values: list[str], higher_is_better: bool | None) -> list[str]:
    """``"best"``, ``"second"`` or ``""`` per shown value. Equal shown values
    share their mark. Nothing is marked without a direction or if all are equal, and
    with only two different values the worse one is not called second best."""
    nums = [None if v == "–" else float(v) for v in values]
    order = sorted({n for n in nums if n is not None}, reverse=bool(higher_is_better))
    if higher_is_better is None or len(order) < 2:
        return [""] * len(values)
    return ["best" if n == order[0] else "second" if len(order) > 2 and n == order[1] else "" for n in nums]


def num(x, digits: int = 2, big: bool = False) -> str:
    """A number for a table: ``digits`` decimals, or with ``big`` a whole number with thin
    thousands separators; "–" for None or NaN."""
    if x is None or not math.isfinite(x):
        return "–"
    if big:
        return f"{x:,.0f}".replace(",", "{,}")
    return f"{x:.{digits}f}"


def prob(x) -> str:
    """A small probability: three decimals, ``<0.001`` below."""
    if x is None or not math.isfinite(x):
        return "–"
    return "0" if x == 0 else r"$<$0.001" if x < 1e-3 else f"{x:.3f}"


def metric_head(name: str, arrow: bool = False) -> str:
    """The column head of a metric: its short name (``HEADS``), its unit, and with ``arrow``
    which way is better."""
    m = REGISTRY[name]
    head = tex(HEADS.get(name, name.replace("_", " "))) + (f" [{tex(m.unit)}]" if m.unit else "")
    return head + ({True: r" $\uparrow$", False: r" $\downarrow$"}.get(m.higher_is_better, "") if arrow else "")
