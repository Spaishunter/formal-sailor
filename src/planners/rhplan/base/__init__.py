"""The receding-horizon planner over the reachable states (doc/codedoc/rhplan/rhplan.md).

``config`` (``RHScenario``) -> ``abstraction`` (``build_window``) -> ``synth``
(``synthesize``) -> ``planner`` (``ModelStore``, ``RHPlanner``) -> ``policy``
(``MDPPolicy``, ``RHPolicy``) -> ``runner`` (``run_mission``, ``run_mission_mdp``).
"""
