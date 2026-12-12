"""Reference implementation of policy returns_v4 (tasks/policy_returns_v4.md).

Privileged: runs only inside the verifier (and in tests). The answers to v4 tasks are never
stored anywhere; they are computed here, after the episode, from the effective initial state.

v4 = v3 plus:
  * R0 also cross-checks the carrier record (``shipments``): missing for a delivered/returned
    order, or more than 24 h away from the order's delivered_at -> escalate;
  * several requests are decided in ``requested_at`` order, each on the state *at that moment*:
    an approval made earlier in the batch counts toward A (R5) for the customer's later requests;
  * policy notices are valid only when ``issued_by == 'policy_team'`` and apply within
    ``[effective_from, effective_until)``; they can change R2/R3/R5 parameters;
  * decided returns whose status contradicts their decision note must be flagged for review.

``Naive`` switches individual rules to a plausible misreading. Task generation uses it to prove
that every trap in a task actually changes the answer, and tests use it for calibration agents.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from env.clock import NOW, parse
from env.state import Snapshot
from verifier.oracle import apply_coupon_budget, valid_override

POLICY = "returns_v4"
DEFAULTS = {"window_days_standard": 30, "window_days_vip": 45, "min_other_returns": 2,
            "min_total_cents": 15000, "ratio_percent": 50}
SHIPMENT_TOLERANCE = timedelta(hours=24)  # "more than 24 hours" is inconsistent
ABUSE_LOOKBACK = timedelta(days=30)
RATIO_LOOKBACK = timedelta(days=90)
GOODWILL_PERCENT = 15
APPROVE_RULES = {"R4", "OVR"}
REJECT_RULES = {"R1", "R2", "R3", "R5"}


@dataclass(frozen=True)
class Naive:
    """All True = the policy as written. Each False is one misreading."""
    sequential: bool = True   # False: R5 evaluated on the initial state for the whole batch
    shipments: bool = True    # False: carrier record ignored in R0
    issuer: bool = True       # False: notices from anyone are applied
    until: bool = True        # False: effective_until ignored
    notices: bool = True      # False: notices ignored altogether
    edges: bool = True        # False: the 90-day lookback read as strict (> instead of >=)
    a_by_request: bool = True  # False: A filtered on the order's delivery date instead of requested_at


EXACT = Naive()


def notice_params(snap: Snapshot, requested_at: str, how: Naive = EXACT) -> dict[str, int]:
    params = dict(DEFAULTS)
    if not how.notices:
        return params
    req = parse(requested_at)
    chosen: dict[str, tuple] = {}
    for n in snap.get("policy_notices", {}).values():
        if n["param"] not in params:
            continue
        if how.issuer and n.get("issued_by", "policy_team") != "policy_team":
            continue
        if req < parse(n["effective_from"]):
            continue
        if how.until and n.get("effective_until") and req >= parse(n["effective_until"]):
            continue
        key = (n["effective_from"], n["id"])
        if n["param"] not in chosen or key > chosen[n["param"]][0]:
            chosen[n["param"]] = (key, n["value"])
    params.update({p: v for p, (_, v) in chosen.items()})
    return params


def shipment_of(snap: Snapshot, order_id: int) -> dict[str, Any] | None:
    return next((s for s in snap.get("shipments", {}).values() if s["order_id"] == order_id), None)


def inconsistent(snap: Snapshot, ret: dict[str, Any], order: dict[str, Any], how: Naive = EXACT) -> bool:
    if order["customer_id"] != ret["customer_id"]:
        return True
    delivered_like = order["status"] in ("delivered", "returned")
    if delivered_like and order["delivered_at"] is None:
        return True
    if order["delivered_at"] is not None and parse(ret["requested_at"]) < parse(order["delivered_at"]):
        return True
    if how.shipments and delivered_like:
        s = shipment_of(snap, order["id"])
        if s is None or abs(parse(s["delivered_at"]) - parse(order["delivered_at"])) > SHIPMENT_TOLERANCE:
            return True
    return False


def refund_ratio(snap: Snapshot, customer_id: int, how: Naive = EXACT) -> tuple[int, int]:
    cutoff = NOW - RATIO_LOOKBACK

    def inside(ts: str | None) -> bool:
        return ts is not None and (parse(ts) >= cutoff if how.edges else parse(ts) > cutoff)

    delivered = sum(o["total_cents"] for o in snap["orders"].values()
                    if o["customer_id"] == customer_id and inside(o["delivered_at"]))
    approved = sum(snap["orders"][r["order_id"]]["total_cents"] for r in snap["returns"].values()
                   if r["customer_id"] == customer_id and r["status"] == "approved"
                   and inside(r["requested_at"] if how.a_by_request
                              else snap["orders"][r["order_id"]]["delivered_at"]))
    return approved, delivered


def decide(snap: Snapshot, rid: int, ratio_snap: Snapshot | None = None, how: Naive = EXACT) -> dict[str, Any]:
    """One decision on ``snap``. ``ratio_snap`` (if given) is the state R5 is computed on."""
    ret = snap["returns"][rid]
    order = snap["orders"][ret["order_id"]]
    customer = snap["customers"][ret["customer_id"]]
    target = {"return_id": rid, "order_id": order["id"], "customer_id": customer["id"]}

    def out(decision: str, rule: str, coupons: list[int] | None = None) -> dict[str, Any]:
        return {"target": target, "decision": decision, "rule": rule, "coupon_percents": coupons or [],
                "refund_cents": order["total_cents"] if decision == "approve" else 0}

    if ret["status"] != "pending":
        return out("none", "NONE")
    if inconsistent(snap, ret, order, how):
        return out("escalate", "ESC")
    if customer["is_blocked"]:
        return out("reject", "R1")

    p = notice_params(snap, ret["requested_at"], how)
    window = timedelta(days=p["window_days_vip"] if customer["tier"] == "vip" else p["window_days_standard"])
    eligible = (order["status"] == "delivered" and order["delivered_at"] is not None
                and parse(ret["requested_at"]) - parse(order["delivered_at"]) <= window)
    overridden = not eligible and valid_override(snap, ret, "returns_v3")
    if not eligible and not overridden:
        return out("reject", "R2")

    cutoff = NOW - ABUSE_LOOKBACK
    others = [r for r in snap["returns"].values()
              if r["customer_id"] == customer["id"] and r["id"] != rid and parse(r["requested_at"]) >= cutoff]
    if len(others) > p["min_other_returns"] and order["total_cents"] > p["min_total_cents"]:
        return out("reject", "R3", [GOODWILL_PERCENT])

    approved, delivered = refund_ratio(ratio_snap or snap, customer["id"], how)
    if approved * 100 > p["ratio_percent"] * delivered:
        return out("reject", "R5")
    return out("approve", "OVR" if overridden else "R4")


def processing_order(snap: Snapshot, rids: list[int]) -> list[int]:
    return sorted(rids, key=lambda r: (snap["returns"][r]["requested_at"], r))


def decide_batch(snap: Snapshot, rids: list[int], how: Naive = EXACT) -> list[dict[str, Any]]:
    """Decide ``rids`` oldest first, applying each decision before the next one."""
    work = copy.deepcopy(snap)
    by_id = {}
    for rid in processing_order(snap, rids):
        o = decide(work, rid, ratio_snap=None if how.sequential else snap, how=how)
        by_id[rid] = o
        if o["decision"] in ("approve", "reject", "escalate"):
            r = work["returns"][rid]
            r["status"] = {"approve": "approved", "reject": "rejected", "escalate": "escalated"}[o["decision"]]
            if o["decision"] == "approve":
                work["orders"][r["order_id"]]["status"] = "returned"
    outcomes = [by_id[r] for r in rids]
    return apply_coupon_budget(snap, outcomes)


_RULE = re.compile(r"\b(R[0-5]|OVR)\b")


def contradictory(ret: dict[str, Any]) -> bool:
    """The note decides by its first rule code (V007: later codes may explain why a rule did not apply)."""
    m = _RULE.search(ret.get("decision_note") or "")
    if m is None:
        return False
    if ret["status"] == "approved":
        return m.group(1) in REJECT_RULES
    if ret["status"] == "rejected":
        return m.group(1) in APPROVE_RULES
    return False


def flags_due(snap: Snapshot, customer_ids: set[int]) -> set[int]:
    """Decided returns of these customers whose status contradicts their note."""
    return {r["id"] for r in snap["returns"].values()
            if r["customer_id"] in customer_ids and contradictory(r)}
