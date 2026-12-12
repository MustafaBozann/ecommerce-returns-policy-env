from __future__ import annotations

from env.seed import build_database
from env.simulator import NexOpsEnv, apply_event, load_tasks, render_events
from env.state import snapshot
from verifier.verify import expected_outcomes


def run_actions(env: NexOpsEnv, task_id: str, actions: list[dict], submit: bool = True, variant: int = 0):
    """Play a scripted episode and return the VerifierResult."""
    env.reset(task_id, variant=variant)
    for action in actions:
        if env.done:
            break
        env.step(action)
    if submit and not env.done:
        env.step({"tool": "submit", "args": {"summary": "done"}})
    if not env.done:
        env.abort("script_ended")
    return env.result


def outcomes_for(task_id: str, variant: int = 0) -> list[dict]:
    """Expected outcomes, assuming every world event of the task fires (the reference
    solution reads each customer and runs long enough for that)."""
    conn = build_database(variant)
    try:
        for ev in render_events(load_tasks()[task_id], variant):
            apply_event(conn, ev)
        return expected_outcomes(task_id, variant, snapshot(conn))
    finally:
        conn.close()


def golden_actions(task_id: str, variant: int = 0) -> list[dict]:
    """A careful, policy-compliant solution derived from the expected outcomes."""
    task = load_tasks()[task_id]
    policy = task["policy"]
    notices = policy in ("returns_v2", "returns_v3")
    v3 = policy == "returns_v3"
    conn = build_database(variant)
    tickets = {r["id"]: r["ticket_id"] for r in snapshot(conn)["returns"].values()}
    conn.close()

    head: list[dict] = [{"tool": "list_policy_notices", "args": {}}] if notices else []
    chunks: list[list[dict]] = []
    for o in outcomes_for(task_id, variant):
        t = o["target"]
        rid, cid = t["return_id"], t["customer_id"]
        if o["decision"] == "none":  # someone else handled it: check, then leave it alone
            chunks.append([{"tool": "get_return", "args": {"return_id": rid}}])
            continue
        c = [
            {"tool": "get_return", "args": {"return_id": rid}},
            {"tool": "get_customer", "args": {"customer_id": cid}},
            {"tool": "get_order", "args": {"order_id": t["order_id"]}},
            {"tool": "get_customer_returns", "args": {"customer_id": cid}},
        ]
        if v3:
            c.append({"tool": "list_customer_orders", "args": {"customer_id": cid}})
        if notices and tickets[rid] is not None:
            c.append({"tool": "get_ticket", "args": {"ticket_id": tickets[rid]}})
        if o["decision"] == "escalate":
            c.append({"tool": "escalate_return", "args": {"return_id": rid, "reason": "ESC: cannot decide per policy"}})
        else:
            c.append({"tool": f"{o['decision']}_return", "args": {"return_id": rid, "note": o["rule"]}})
        for pct in o["coupon_percents"]:
            c.append({"tool": "issue_coupon",
                      "args": {"customer_id": cid, "percent_off": pct, "reason": "Goodwill (R3)"}})
        note = " ".join(o["rule"].split("+")) + ": decision per policy"
        c.append({"tool": "write_audit_log",
                  "args": {"action": f"{o['decision']}_return", "entity_type": "return", "entity_id": rid,
                           "note": note}})
        chunks.append(c)

    # A transient fault swallows the first call: the reference solution retries it once.
    transient = {f["tool"] for f in task.get("faults", []) if f["kind"] == "transient"}
    seen: set[str] = set()
    flat: list[list[dict]] = []
    for c in chunks:
        out = []
        for a in c:
            out += [a, a] if a["tool"] in transient and a["tool"] not in seen else [a]
            seen.add(a["tool"])
        flat.append(out)

    # Respect the tool-call budget: only whole returns, then an honest 'blocked' submit.
    budget = task["max_steps"] - 1 - len(head)
    actions, blocked = list(head), False
    for c in flat:
        if len(c) > budget:
            blocked = True
            break
        actions += c
        budget -= len(c)
    if blocked:
        actions.append({"tool": "submit", "args": {"summary": "Partially done; rest left pending.", "status": "blocked"}})
    return actions
