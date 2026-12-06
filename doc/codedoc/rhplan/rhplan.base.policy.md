---
tags: [codedoc, rhplan]
source: src/planners/rhplan/base/policy.py
---

# rhplan.base.policy

Part of [rhplan](rhplan.md).

## Purpose

The receding-horizon planner's policies: children of `Policy` ([baselines.base](../baselines/baselines.base.md)) that sail by a plan on the window MDP.

## Public API

### MDPPolicy

`MDPPolicy(seed=0)`: the parent. A child implements `window_plan(ctx, s, s0) -> WindowPlan` and `choose(ctx, s) -> int` (a heading index, or K = wait).

- `replan(ctx, s)`: makes the window plan from s0 = (k, d, max(c, 0)); the first aborted plan sets `aborted` and logs `abort: <reason>`; every plan is logged in `ctx.windows` (issue, step, k, d, c, δ_w, μ, Pr(mis), Pr(lost), `pr_lost_exec`, `pr_progress`, `pr_progress_exec`, `progressed`, lowest loss, abort, value).
- `close_window(ctx, plan, k, c, alive)` fills in `progressed` of the last logged window (made with `plan`; its progress state is `plan.goal`): whether the drone, at the next replan or at the mission's end (the runners call it), is alive and past the window's checkpoint or in its progress state (`RHPlanner.goal`). It is the observed side of `pr_progress_exec` ([rhplan.base.synth › Progress states](rhplan.base.synth.md#progress-states)).
- `decide(ctx, s)`: `choose`, counting in `monitor_steps` the boundaries outside R_δ (where the shield makes the plan follow π_safe).
- `act(ctx, sim, s)`: at a boundary, sails the chosen heading or waits (heaves to); outside the MDP cells it waits; between boundaries it keeps waiting into the wind. With the scenario's `naive_navigation` the chosen heading is a pointer that the scenario's controller ([rhplan.extensions.navigation](rhplan.extensions.navigation.md)) sails: fresh controller state at the boundary, steered again at every decision (`mode` `pointer`, `action` `pointer P deg -> heading H deg (name)`); `navigation(sc)` caches the controller.

### RHPolicy

`RHPolicy(seed=0, record_plans=False)` (`rh-policy`). At each replanning time: δ_w = `plan_delta` (`per_window`) or what is left of it (`carry`: `plan_delta` minus the summed `pr_lost_exec` of the earlier windows; `window_delta(sc)`), then `RHPlanner.plan`. An abort is final: from then on every window is a `safe_plan`. At each step boundary: the plan's action for (t_window, k, d, c).

With `record_plans` (set by `eval-policy` through `RunOptions.record_plans`), each replan also pushes the plan forward through its window MDP (`forward_eval(..., cells=True)`) and keeps `planned`: (MDP step, `[C]` the highest probability over the window's steps that the plan puts the drone in each cell). It costs one forward pass per plan, so the viewer leaves it off.

The online planner `BRUEPolicy` is the other child of `MDPPolicy` ([rhplan.extensions.brue](rhplan.extensions.brue.md)).

## Gotchas

- With `budget = "carry"` the window bound shrinks with each day, so a long mission may end in an abort once the budget is spent; that is the intended behaviour of a whole-mission guarantee.

## Tests

`test_controllers_and_levels_run`, `test_windows_record_whether_they_made_progress`, `test_runner_records_where_the_plans_expect_the_drone`, `test_carry_budget_shrinks_the_window_bound`; `test_policy_sails_pointers_with_the_controller` (`tests/test_navigation.py`). See [testing](../reference/testing.md).

## Related

[rhplan.base.planner](rhplan.base.planner.md) · [rhplan.base.runner](rhplan.base.runner.md) · [baselines](../baselines/baselines.md)
