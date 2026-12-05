"""``eval-policy``: staged, reproducible evaluation of planner policies.

The config (``config.EvalConfig``) says what to evaluate on, the flags who sails
(``agents.Agent``). Stages, each working on the output folder
(``folder.EvalFolder``), so each can be rerun on its own; ``cli.Evaluation``
runs them in order:

1. maps: check each map file against its sha256 (``MapSpec.path``);
2. ``rollouts.Rollouts``: sail the policy and the baselines on every run of each
   map and save the raw trajectories as parquet;
3. ``stats.Statistics``: compute metrics from the saved trajectories only, then
   means, 95 % intervals and paired tests;
4. ``report.QuartoReport``: a Quarto (LaTeX) PDF (tables and figures in
   ``reportlib.Report``); ``watch.Watch``: the runs, re-sailed in the viewer.

Policies are loaded through the viewer's policy registry
(``simulator.viewer.policies``), so this package never imports ``planners``.
See ``doc/codedoc/evaluation/evaluation.md``.
"""
