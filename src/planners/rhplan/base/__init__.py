"""The receding-horizon planner over the reachable states (doc/codedoc/rhplan/rhplan.md).

``config`` (``RHScenario``) -> ``abstraction`` (``build_window``) -> ``synth``
(``synthesize``) -> ``planner`` (``ModelStore``) -> ``policy`` (``MDPPolicy``,
``RHPolicy``) -> ``runner`` (``RHMissionRunner``) -> ``session`` (``RHSession``: one map
and scenario with all of the above; ``plan``, ``first_window``, ``run_mission``,
``run_mission_mdp``, ``with_settings``).
"""
