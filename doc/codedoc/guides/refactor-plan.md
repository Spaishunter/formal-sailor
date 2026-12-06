---
tags: [codedoc, architecture, refactor]
---

# Refactor plan: deepening modules

Back to [index](../README.md).

An architecture review on 2026-12-05 looked at the most-changed parts of the code (`planners/rhplan`, `simulator/evaluation`, `simulator/viewer`). It found places where callers have to know too much about the code they call. This note records the decisions taken for each candidate. All five candidates (6, 1, 3, 2, 4, 5) are implemented. Once a candidate is done, move its facts into the module notes and delete its section here.

Vocabulary:

- A **module** is anything with an interface and an implementation.
- A module is **deep** when a small interface hides a lot of behaviour, and **shallow** when its interface is nearly as complex as its implementation.
- A **seam** is a place where behaviour can be swapped without editing the caller.
- An **adapter** is what fills a seam.
- **Locality** means the knowledge needed to change something lives in one place.

## Order

6 → 1 → 3 → 2 → 4 → 5, because each candidate builds on the one before. **6 is done** (model fields of `RHScenario`, [rhplan.base.config › Model fields](../rhplan/rhplan.base.config.md#model-fields)), **and so are 1** (the RH session, [rhplan.base.session](../rhplan/rhplan.base.session.md)) **and 3** (the plan record, [viewer.planrecords](../viewer/viewer.planrecords.md)) **and 2** (the policy-source seam, [viewer.policies](../viewer/viewer.policies.md)) **and 4** (the episode store, [evaluation.episodes](../evaluation/evaluation.episodes.md)) **and 5** (the runner interface, [viewer.runner](../viewer/viewer.runner.md)).

- 6 classifies the scenario fields that 1's rule for settings variants depends on.
- 3's plan record is what 4's episode store writes.
- 5 needs 2 and 4 in place first.

Candidates 1–4 touch files that had uncommitted changes at the time of the review, so they build on that work.

## Glossary

The proposed names for the new modules. Rename them freely when implementing, but keep this table in step.

| Term | Meaning |
|---|---|
| **RH session** | One map + one `RHScenario` with everything planning on them needs: environment, resolved scenario, forecaster, model store, progress automaton (`RHSession`, implemented). |
| **model field** | An `RHScenario` field that changes the window MDP, so it is part of the model cache key. Every field is one unless it is in `RHScenario.NOT_MODEL` (implemented). |
| **settings variant** | An RH session with some fields changed (`RHSession.with_settings`, implemented). It shares the model store if only fields that are not model fields changed. |
| **plan record** | What one replan predicted (`pr_mis`, `pr_lost`, …) and cost (states, rollouts, `synth_s`, …), plus optionally where it expected the drone and its value map. Typed; it crosses the policy-source seam (`PlanRecords`, implemented). |
| **policy source** | The adapter a planner registers under `sailor_sim.policies`. It is the only code that reads its own results folder (`PolicySource`, implemented). |
| **episode** | One sailed mission in an evaluation: trajectory, side files, meta row. |
| **episode store** | The module that writes, reads and copies episodes (the evaluation folder and the baseline cache are two roots of it; `EpisodeStore`, implemented). |
| **mission status** | The small value a mission runner reports: checkpoints done/total, outcome, lost reason, hours (`MissionStatus`, implemented; the current action stays the controller's `action`). |

## Not pursued

- **7 · Map-canvas module for the viewers** (`Viewer`/`MultiViewer`): dropped for now. The friction (`MultiViewer` skipping `Viewer.__init__` through `_init_state`, and 11 `runner is None` branches) stays inside `viewer/`, which produces few bugs. Revisit after 5.
- **Merging the engine's three physics copies** (`simulation` / `batch` / `batch_torch`): the duplication is deliberate and guarded by the equivalence tests ([engine.batch](../engine/engine.batch.md)).

## Related

[architecture](architecture.md) · [roadmap](roadmap.md) · [rhplan](../rhplan/rhplan.md) · [evaluation](../evaluation/evaluation.md) · [viewer.policies](../viewer/viewer.policies.md)
