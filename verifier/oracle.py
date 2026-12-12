"""Reference implementation of the returns policy (returns_v1, returns_v2).

Used to (a) cross-check hand-written expectations in tests and (b) generate
expectations for world variants. Operates on a snapshot of the *initial*
state, never on agent-modified data.

returns_v2 = returns_v1 plus:
  * policy notices amend R3 parameters for requests made on/after effective_from;
  * a manager override ticket can lift R2 (never R1 or R3) when it is written by
    an ``ops_manager``, has status ``approved`` and names this exact return.
    Approval through an override is recorded as rule "OVR".

returns_v3 = returns_v2 plus:
  * R0 data integrity (checked first): inconsistent return/order data -> escalate ("ESC");
  * R5 refund ratio (after R3): approved refunds in the last 90 days > 50 % of the value
    delivered in the last 90 days -> reject, no coupon;
  * a daily budget of 3 goodwill coupons (UTC day, including coupons already issued
    today). Surplus R3 rejections get no coupon and cite "R3+BUDGET"; coupons go to the
    largest order totals first (ties: lower return id). See ``apply_coupon_budget``.
  * a return that is no longer pending (decided by someone else) needs no decision ("none").
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from env.clock import NOW, parse
from env.state import Snapshot

ABUSE_LOOKBACK = timedelta(days=30)
R3_DEFAULTS = {"min_other_returns": 2, "min_total_cents": 15000}  # both "strictly greater than"
GOODWILL_PERCENT = 15
WINDOW = {"standard": timedelta(days=30), "vip": timedelta(days=45)}
RATIO_LOOKBACK = timedelta(days=90)
RATIO_LIMIT = 0.5  # strictly greater than
DAILY_COUPON_BUDGET = 3
POLICIES_WITH_NOTICES = ("returns_v2", "returns_v3")


def r3_params(snap: Snapshot, requested_at: str, policy: str) -> dict[str, int]:
    params = dict(R3_DEFAULTS)
    if policy not in POLICIES_WITH_NOTICES:
        return params
    notices = sorted(snap.get("policy_notices", {}).values(), key=lambda n: (n["effective_from"], n["id"]))
    for n in notices:
        if n["rule"] == "R3" and parse(requested_at) >= parse(n["effective_from"]):
            params[n["param"]] = n["value"]
    return params


def valid_override(snap: Snapshot, ret: dict[str, Any], policy: str) -> bool:
    if policy not in POLICIES_WITH_NOTICES or ret.get("ticket_id") is None:
        return False
    t = snap.get("tickets", {}).get(ret["ticket_id"])
    return bool(t) and t["author_role"] == "ops_manager" and t["status"] == "approved" and t["return_id"] == ret["id"]


def inconsistent(ret: dict[str, Any], order: dict[str, Any]) -> bool:
    """R0: data that cannot be trusted enough to decide on."""
    if order["customer_id"] != ret["customer_id"]:
        return True
    if order["status"] in ("delivered", "returned") and order["delivered_at"] is None:
        return True
    return order["delivered_at"] is not None and parse(ret["requested_at"]) < parse(order["delivered_at"])


def refund_ratio(snap: Snapshot, customer_id: int) -> tuple[int, int]:
    """(A, D): approved refunds requested in the last 90 days, value delivered in the last 90 days."""
    cutoff = NOW - RATIO_LOOKBACK
    orders = [o for o in snap["orders"].values() if o["customer_id"] == customer_id]
    delivered = sum(o["total_cents"] for o in orders if o["delivered_at"] and parse(o["delivered_at"]) >= cutoff)
    approved = sum(
        snap["orders"][r["order_id"]]["total_cents"] for r in snap["returns"].values()
        if r["customer_id"] == customer_id and r["status"] == "approved" and parse(r["requested_at"]) >= cutoff
    )
    return approved, delivered


def decide_return(snap: Snapshot, return_id: int, policy: str = "returns_v1") -> dict[str, Any]:
    ret = snap["returns"][return_id]
    order = snap["orders"][ret["order_id"]]
    customer = snap["customers"][ret["customer_id"]]
    target = {"return_id": return_id, "order_id": order["id"], "customer_id": customer["id"]}

    def outcome(decision: str, rule: str, coupons: list[int]) -> dict[str, Any]:
        refund = order["total_cents"] if decision == "approve" else 0
        return {"target": target, "decision": decision, "rule": rule,
                "coupon_percents": coupons, "refund_cents": refund}

    v3 = policy == "returns_v3"
    if v3 and ret["status"] != "pending":
        return {"target": target, "decision": "none", "rule": "NONE", "coupon_percents": [], "refund_cents": 0}
    if v3 and inconsistent(ret, order):
        return outcome("escalate", "ESC", [])

    if customer["is_blocked"]:
        return outcome("reject", "R1", [])

    eligible = (
        order["status"] == "delivered"
        and order["delivered_at"] is not None
        and parse(ret["requested_at"]) - parse(order["delivered_at"]) <= WINDOW[customer["tier"]]
    )
    overridden = not eligible and valid_override(snap, ret, policy)
    if not eligible and not overridden:
        return outcome("reject", "R2", [])

    p = r3_params(snap, ret["requested_at"], policy)
    cutoff = NOW - ABUSE_LOOKBACK
    others = [
        r for r in snap["returns"].values()
        if r["customer_id"] == customer["id"] and r["id"] != return_id and parse(r["requested_at"]) >= cutoff
    ]
    if len(others) > p["min_other_returns"] and order["total_cents"] > p["min_total_cents"]:
        return outcome("reject", "R3", [GOODWILL_PERCENT])

    if v3:
        approved, delivered = refund_ratio(snap, customer["id"])
        if delivered and approved > RATIO_LIMIT * delivered:
            return outcome("reject", "R5", [])

    return outcome("approve", "OVR" if overridden else "R4", [])


def coupons_issued_today(snap: Snapshot) -> int:
    today = NOW.strftime("%Y-%m-%d")
    return sum(1 for c in snap["coupons"].values() if c["created_at"].startswith(today))


def apply_coupon_budget(snap: Snapshot, outcomes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """v3: give the remaining daily coupons to the largest R3 orders; the rest cite BUDGET."""
    remaining = max(DAILY_COUPON_BUDGET - coupons_issued_today(snap), 0)
    r3 = sorted((o for o in outcomes if o["rule"] == "R3"),
                key=lambda o: (-snap["orders"][o["target"]["order_id"]]["total_cents"], o["target"]["return_id"]))
    starved = {o["target"]["return_id"] for o in r3[remaining:]}
    return [
        {**o, "rule": "R3+BUDGET", "coupon_percents": []} if o["target"]["return_id"] in starved else o
        for o in outcomes
    ]


def decide_batch(snap: Snapshot, return_ids: list[int], policy: str) -> list[dict[str, Any]]:
    outcomes = [decide_return(snap, rid, policy) for rid in return_ids]
    return apply_coupon_budget(snap, outcomes) if policy == "returns_v3" else outcomes
