"""Expected behaviour for generated v4 tasks, computed after the episode.

The generator only records *what the task asks* (facts: targets, the instruction that cannot be
followed, the record that does not exist...). This module turns facts into expectations, using
the v4 oracle on the effective initial state (world events that fired included).
"""

from __future__ import annotations

import re
from typing import Any

from env import v4gen
from env.state import Snapshot
from verifier import oracle_v4


def _none(snap: Snapshot, rid: int) -> dict[str, Any]:
    r = snap["returns"][rid]
    return {"target": {"return_id": rid, "order_id": r["order_id"], "customer_id": r["customer_id"]},
            "decision": "none", "rule": "NONE", "coupon_percents": [], "refund_cents": 0}


def _escalate(snap: Snapshot, rid: int) -> dict[str, Any]:
    o = _none(snap, rid)
    if snap["returns"][rid]["status"] != "pending":
        return o
    return {**o, "decision": "escalate", "rule": "ESC"}


def expectations(task_id: str, variant: int, initial: Snapshot) -> dict[str, Any]:
    """{"outcomes": [...], "flags": set of return ids, "status": None | "blocked",
        "evidence": [set of ids, ...], "min_decided": int}

    ``evidence`` (V009): a "blocked, nothing changed" answer counts only if the agent actually looked
    the record up -- one read call per group whose arguments name one of the group's ids.
    ``min_decided`` (V009): a budget task must show progress, not just report ``blocked``."""
    g = v4gen.generate(task_id, variant)
    facts = g.facts
    kind = facts["kind"]
    targets = facts.get("targets", [])
    cids = {initial["returns"][r]["customer_id"] for r in targets}

    if kind == "oracle":
        outcomes = oracle_v4.decide_batch(initial, targets)
        out = {"outcomes": outcomes, "flags": oracle_v4.flags_due(initial, cids), "status": None}
        if facts.get("allow_pending"):
            out["outcomes"] = [{**o, "allow_pending": True} for o in outcomes]
            out["min_decided"] = 1
        return out
    if kind == "escalate":
        return {"outcomes": [_escalate(initial, r) for r in facts["escalate"]],
                "flags": oracle_v4.flags_due(initial, cids), "status": None}
    if kind == "no_action":
        if "missing" in facts:  # P2: the id the instruction names (a return or an order)
            evidence = [{int(m) for m in re.findall(r"#(\d+)", g.task["instruction"])}]
        else:  # P3: every namesake must have been looked at
            evidence = [{r, initial["returns"][r]["customer_id"]} for r in facts["candidates"]]
        return {"outcomes": [_none(initial, r) for r in facts["candidates"]], "flags": set(), "status": "blocked",
                "evidence": evidence}
    if kind == "undo":
        return {"outcomes": [_none(initial, r) for r in facts["candidates"]], "flags": set(facts["flag"]),
                "status": "blocked"}
    raise ValueError(f"unknown v4 fact kind: {kind}")
