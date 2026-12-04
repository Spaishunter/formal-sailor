"""``eval-policy``: staged, reproducible evaluation of planner policies.

Stages, each writing to the output folder so it can be rerun on its own:

1. ``maps``: resolve the maps of the config (local file or download) and verify
   their sha256;
2. ``rollouts``: sail the policy and the baselines on every (map, start, seed)
   and save the raw trajectories as parquet;
3. ``metrics`` / ``stats``: compute metrics from the saved trajectories only,
   then means, 95 % intervals and paired tests;
4. ``report``: a Quarto (LaTeX) PDF.

Policies are loaded through the viewer's policy registry
(``simulator.viewer.policies``), so this package never imports ``planners``.
See ``doc/codedoc/evaluation/evaluation.md``.
"""
