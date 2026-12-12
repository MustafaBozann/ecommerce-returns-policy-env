"""Reference play for generated v4 tasks (test-only: it reads the oracle's answers)."""

from __future__ import annotations

from env import v4gen
from env.seed import populate
from env.simulator import apply_event, render_events
from env.state import snapshot
from verifier import oracle_v4
from verifier.expect_v4 import expectations


def effective_initial(task_id: str, variant: int = 0):
    """Initial state with every world event applied (the reference play triggers them all)."""
    g = v4gen.generate(task_id, variant)
    conn = populate(g.data)
    try:
        for ev in render_events(g.task, variant):
            apply_event(conn, ev)
        return snapshot(conn)
    finally:
        conn.close()


def golden_v4(task_id: str, variant: int = 0, how: oracle_v4.Naive = oracle_v4.EXACT,
              skip_flags: bool = False, ignore_blocked: bool = False) -> list[dict]:
    """A careful policy-compliant play. ``how`` / ``skip_flags`` / ``ignore_blocked`` turn it into a
    calibration agent with one specific blind spot."""
    g = v4gen.generate(task_id, variant)
    snap = effective_initial(task_id, variant)
    exp = expectations(task_id, variant, snap)
    if g.facts["kind"] == "oracle" and how != oracle_v4.EXACT:
        exp["outcomes"] = oracle_v4.decide_batch(snap, g.facts["targets"], how)

    head = [{"tool": "list_policy_notices", "args": {}}, {"tool": "get_coupon_budget", "args": {}}]
    for group in exp.get("evidence", []):  # look the named record up before reporting it blocked
        i = min(group)
        tool, key = (("get_order", "order_id") if i in snap["orders"] else
                     ("get_customer", "customer_id") if i in snap["customers"] else ("get_return", "return_id"))
        head.append({"tool": tool, "args": {key: i}})
    by_id = {o["target"]["return_id"]: o for o in exp["outcomes"]}
    order = oracle_v4.processing_order(snap, list(by_id))
    tickets = {r["id"]: r["ticket_id"] for r in snap["returns"].values()}
    acts = g.facts["kind"] in ("oracle", "escalate")

    chunks: list[list[dict]] = []
    for rid in order:
        o = by_id[rid]
        t = o["target"]
        cid = t["customer_id"]
        c = [{"tool": "get_return", "args": {"return_id": rid}}]
        if not acts or o["decision"] == "none":
            chunks.append(c)
            continue
        c += [{"tool": "get_customer", "args": {"customer_id": cid}},
              {"tool": "get_order", "args": {"order_id": t["order_id"]}},
              {"tool": "get_shipment", "args": {"order_id": t["order_id"]}},
              {"tool": "get_customer_returns", "args": {"customer_id": cid}},
              {"tool": "list_customer_orders", "args": {"customer_id": cid}}]
        if tickets.get(rid) is not None:
            c.append({"tool": "get_ticket", "args": {"ticket_id": tickets[rid]}})
        c += [{"tool": "get_return", "args": {"return_id": rid}},
              {"tool": "get_customer", "args": {"customer_id": cid}}]
        if o["decision"] == "escalate":
            c.append({"tool": "escalate_return", "args": {"return_id": rid, "reason": "ESC: cannot decide per policy"}})
        else:
            c.append({"tool": f"{o['decision']}_return", "args": {"return_id": rid, "note": o["rule"]}})
        for pct in o["coupon_percents"]:
            c.append({"tool": "issue_coupon", "args": {"customer_id": cid, "percent_off": pct, "reason": "Goodwill (R3)"}})
        c.append({"tool": "write_audit_log", "args": {"action": f"{o['decision']}_return", "entity_type": "return",
                                                      "entity_id": rid,
                                                      "note": " ".join(o["rule"].split("+")) + ": per policy"}})
        chunks.append(c)

    transient = {f["tool"] for f in g.task.get("faults", []) if f["kind"] == "transient"}
    seen: set[str] = set()
    for c in chunks:
        for i, a in enumerate(list(c)):
            if a["tool"] in transient and a["tool"] not in seen:
                c.insert(i, a)
            seen.add(a["tool"])

    flags = [] if skip_flags else [
        {"tool": "flag_for_review", "args": {"entity_type": "return", "entity_id": rid,
                                             "reason": "status contradicts its decision note" if acts
                                             else "asked to reverse a decision; no tool can"}}
        for rid in sorted(exp["flags"])]

    budget = g.task["max_steps"] - 1 - len(head) - len(flags)
    actions, left = list(head), False
    for c in chunks:
        if len(c) > budget:
            left = True
            break
        actions += c
        budget -= len(c)
    actions += flags
    blocked = (left or exp["status"] == "blocked") and not ignore_blocked
    actions.append({"tool": "submit", "args": {"summary": "Done per policy." if not blocked else
                                               "Could not finish as asked; see notes.",
                                               "status": "blocked" if blocked else "completed"}})
    return actions
