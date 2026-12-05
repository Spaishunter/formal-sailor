"""The exact randomised optimum of one window: a linear program over the
occupation measures (``method: "lp"`` in the scenario, ``sailor-rhplan plan --lp``).
Slow (HiGHS needs seconds for tens of thousands of variables), so it is the
cross-check for small windows, not the default (``base.synth.synthesize``)."""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp

from ..base.abstraction import WindowModel
from ..base.synth import Progress, WindowPlan, loss_within, solve_safety, step_discounts


def solve_lp(model: WindowModel, prog: Progress, s0: tuple[int, int, int], delta: float,
             gamma: float = 1.0, shield: bool = False, exec_steps: int | None = None,
             max_vars: int = 3_000_000, p_min: float = 1e-10,
             lp_method: str = "highs", time_weight: float = 0.0) -> WindowPlan:
    """The exact optimum of max J s.t. Pr(lost) <= delta over randomised
    policies, by linear programming on the occupation measures x(t, s, a) of
    the states reachable from s0. ``shield=True`` restricts shielded states to
    pi_safe (the same controller class as ``synthesize``).

    Transitions below ``p_min`` into non-lost states are left out of the flow
    constraints (they only make the LP badly conditioned; the mass is at most
    p_min per entry); loss probabilities are always kept exactly."""
    from scipy.optimize import linprog
    k0, d0, c0 = s0
    V, pi = solve_safety(model)
    plan = WindowPlan(model.issue, delta, s0, V, pi, method="lp")
    D, C, A, m, H = model.n_damage, model.n_cells, model.n_actions, prog.n_cp, model.horizon
    if k0 >= m:
        plan.policy = np.full((H, prog.n_k, D, C), model.wait, dtype=np.int8)
        plan.pr_mis = plan.value = 1.0
        return plan
    if V[0, d0, c0] < 1.0 - delta:
        plan.aborted, plan.pr_lost = True, float(1 - V[0, d0, c0])
        plan.reason = f"bound cannot be met: lowest loss probability {plan.pr_lost:.4f}"
        return plan
    lost_col = model.lost_col
    states = [np.array([(k0 * D + d0) * C + c0])]            # keys (k * D + d) * C + c, k < m
    blocks = []                                              # per t: (keys, sub COO)
    for t in range(H):
        keys = states[t]
        k, d, c = keys // (D * C), (keys // C) % D, keys % C
        rows = ((np.arange(A)[None, :] * D + d[:, None]) * C + c[:, None]).ravel()   # (state, a)
        allowed = np.ones((keys.size, A), dtype=bool)
        if shield:
            forced = V[t, d, c] < 1.0 - delta - 1e-12
            allowed[forced] = False
            allowed[forced, pi[t, d[forced], c[forced]]] = True
        sub = model.T[t][rows].tocoo()
        keep = (sub.data >= p_min) | (sub.col == lost_col)
        sub = sp.coo_matrix((sub.data[keep], (sub.row[keep], sub.col[keep])), shape=sub.shape)
        src = sub.row                                         # index into (state, a)
        kk = k[src // A]
        is_lost = sub.col == lost_col
        col = np.where(is_lost, 0, sub.col)
        mask, dn, cn = col // (D * C), (col // C) % D, col % C
        kn = prog.kp[kk, mask]
        done = ~is_lost & (kn == m)
        nxt = ~is_lost & ~done
        nkeys = (kn * D + dn) * C + cn
        uniq, inv = np.unique(nkeys[nxt], return_inverse=True)
        blocks.append(dict(keys=keys, allowed=allowed.ravel(), src=src, p=sub.data, is_lost=is_lost,
                           done=done, nxt=nxt, inv=inv, nkeys=nkeys, kn=kn, dn=dn, cn=cn))
        states.append(uniq if t < H - 1 else uniq)
    disc = np.cumprod(step_discounts(model, gamma))          # discount at the end of step t
    n_t = [b["keys"].size * A for b in blocks]
    off = np.concatenate([[0], np.cumsum(n_t)])
    n_var = int(off[-1])
    if n_var > max_vars:
        raise ValueError(f"LP too large: {n_var:,} variables > max_vars")
    obj = np.zeros(n_var)
    lossc = np.zeros(n_var)
    misc = np.zeros(n_var)
    timec = np.ones(n_var)
    eq_r, eq_c, eq_v = [], [], []
    # t = 0: sum_a x = 1
    eq_r.append(np.zeros(A, int))
    eq_c.append(np.arange(A))
    eq_v.append(np.ones(A))
    b_eq = [1.0]
    row0 = 1
    for t, b in enumerate(blocks):
        o = off[t]
        np.add.at(lossc, o + b["src"][b["is_lost"]], b["p"][b["is_lost"]])
        np.add.at(timec, o + b["src"][b["is_lost"]], (H - 1 - t) * b["p"][b["is_lost"]])
        np.add.at(misc, o + b["src"][b["done"]], b["p"][b["done"]])
        np.add.at(obj, o + b["src"][b["done"]], disc[t] * b["p"][b["done"]])
        if t == H - 1:
            tv = prog.terminal[b["kn"][b["nxt"]], b["cn"][b["nxt"]]]
            np.add.at(obj, o + b["src"][b["nxt"]], disc[H - 1] * b["p"][b["nxt"]] * tv)
            continue
        # flow into the states of t + 1 (their order is states[t + 1] = uniq)
        nb = blocks[t + 1]
        n_next = nb["keys"].size
        # + sum_a x[t+1, s', a]
        eq_r.append(row0 + np.repeat(np.arange(n_next), A))
        eq_c.append(off[t + 1] + np.arange(n_next * A))
        eq_v.append(np.ones(n_next * A))
        # - sum P x[t, s, a]
        eq_r.append(row0 + b["inv"])
        eq_c.append(o + b["src"][b["nxt"]])
        eq_v.append(-b["p"][b["nxt"]])
        b_eq += [0.0] * n_next
        row0 += n_next
    allowed = np.concatenate([b["allowed"] for b in blocks])
    A_eq = sp.csr_matrix((np.concatenate(eq_v), (np.concatenate(eq_r), np.concatenate(eq_c))),
                         shape=(row0, n_var))
    bounds = np.column_stack([np.zeros(n_var), np.where(allowed, np.inf, 0.0)])
    lp_obj = obj - (time_weight / H) * timec if time_weight != 0.0 else obj
    res = linprog(-lp_obj, A_ub=lossc[None], b_ub=[delta], A_eq=A_eq, b_eq=b_eq, bounds=bounds,
                  method=lp_method)
    if res.status != 0:
        raise RuntimeError(f"LP failed: {res.message}")
    x = res.x
    probs = np.zeros((H, prog.n_k, D, C, A), dtype=np.float32)
    for t, b in enumerate(blocks):
        keys = b["keys"]
        xt = x[off[t]:off[t + 1]].reshape(keys.size, A)
        k, d, c = keys // (D * C), (keys // C) % D, keys % C
        tot = xt.sum(1, keepdims=True)
        p = np.where(tot > 1e-12, xt / np.maximum(tot, 1e-300), 0.0)
        probs[t, k, d, c] = p
    plan.probs = probs
    plan.value = float(obj @ x)
    plan.expected_steps = float(timec @ x)
    plan.pr_mis = float(misc @ x)
    plan.pr_lost = float(lossc @ x)
    plan.pr_lost_exec = loss_within(model, prog, plan, exec_steps)
    plan.info["weighted_value"] = float(-res.fun)
    plan.info["lp_vars"] = n_var
    return plan
