"""Tables and figures of the evaluation report, for the cells of ``report/report.qmd``.
Reads only the output folder (``EvalFolder``). ``Report`` puts the parts together:

- ``base``: the data (``ReportBase``: folder, agents, episodes, means, orderings);
- ``tables``: the LaTeX tables; ``latex`` and ``settings`` the text helpers they use;
- ``compute``: what the window MDPs cost;
- ``mapviews``: the figures on a map (route page, weather series, ``map_axes``);
- ``charts``: the other figures.
"""

from __future__ import annotations

from .base import PALETTE, RANKS, ReportBase, episode_key, loads, result_key
from .charts import ChartsMixin
from .compute import ComputeMixin
from .latex import HEADS, metric_head, num, prob, rank_marks, raw_latex, tabular, tex, vertical, wrapped
from .mapviews import MapViewsMixin
from .settings import SETTING_NOTES, describe_settings
from .tables import TablesMixin


class Report(TablesMixin, ComputeMixin, MapViewsMixin, ChartsMixin, ReportBase):
    """The tables and figures of the evaluation in ``out``."""


__all__ = ["HEADS", "PALETTE", "RANKS", "SETTING_NOTES", "Report", "ReportBase", "describe_settings",
           "episode_key", "loads", "metric_head", "num", "prob", "rank_marks", "raw_latex", "result_key",
           "tabular", "tex", "vertical", "wrapped"]
