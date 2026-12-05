"""What the policies' scenario settings mean, for the configuration table."""

from __future__ import annotations

import json

#: what each scenario setting of the configuration table does (``rhplan.base.config.RHScenario``)
SETTING_NOTES = {
    "window_days": "length of each window MDP, in days of forecast",
    "n_headings": "number of heading actions K (plus waiting)",
    "coarsen": "after the executed part, open-water cells far from the drone are grouped into coarse states",
    "coarse_growth": "size of a coarse group, about this times its distance from the drone",
    "late_step_hours": "longer MDP steps after the first day, in hours per following day ([] = off)",
    "late_est_dt_s": "engine step of the rollouts on those longer steps, in s (null = the normal 300 s)",
    "naive_navigation": "heading actions become pointers that this controller sails (direct, tacking, vmg, line)",
    "reachable_only": "obsolete and ignored (window MDPs always hold only the reachable states now)",
    "time_discount": "discount of the mission value per step: below 1 prefers reaching checkpoints sooner",
    "time_weight": "penalty on the expected time in the plan objective",
    "delta": "bound on the loss probability per window",
}


def describe_settings(st: dict) -> str:
    """A policy's settings in a few words, e.g. "5-day window, 16 headings, coarse states
    (growth 0.5), direct navigation"; "the map scenarios as they are" without any."""
    parts = []
    if "window_days" in st:
        parts.append(f"{st['window_days']:g}-day window")
    if "n_headings" in st:
        parts.append(f"{st['n_headings']} headings")
    if st.get("coarsen"):
        parts.append("coarse states" + (f" (growth {st['coarse_growth']:g})" if "coarse_growth" in st else ""))
    elif "coarsen" in st:
        parts.append("fine states")
    late = st.get("late_step_hours") or []
    if late:
        parts.append(("later days in " if len(late) == 1 else "day 2 in ")
                     + " h, then ".join(str(h) for h in late) + " h steps")
        if st.get("late_est_dt_s") is not None:
            parts[-1] += f" (rollouts at {st['late_est_dt_s']:g} s)"
    if st.get("naive_navigation"):
        parts.append(f"{st['naive_navigation']} navigation")
    if st.get("reachable_only"):
        parts.append("reachable states only (obsolete setting, now always so)")
    done = {"window_days", "n_headings", "coarsen", "coarse_growth", "late_step_hours", "late_est_dt_s",
            "naive_navigation", "reachable_only"}
    parts += [f"{k} = {json.dumps(v)}" for k, v in st.items() if k not in done]
    return ", ".join(parts) or "the map scenarios as they are"
