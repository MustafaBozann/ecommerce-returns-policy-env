"""Deterministic world variants (anti-memorisation).

``perturb(base, variant)`` produces a semantically equivalent world:
  * every customer / order / return id is shifted by a variant-specific offset,
  * names and emails are reshuffled,
  * order totals are jittered by up to +/-15 % while staying on the same side
    of every R3 threshold (EUR 120.00 amended, EUR 150.00 base); an amount
    exactly on a threshold stays exact,
  * dates are NOT changed: several tasks sit on exact day boundaries.

The verifier recomputes expected outcomes for a variant with the oracle and
refuses to score if a variant ever changes a decision (generator bug guard).
"""

from __future__ import annotations

import random
import re

THRESHOLDS_CENTS = (12000, 15000)  # base R3 + policy-notice amendment

_FIRST = ["Alice", "Bob", "Carol", "Dan", "Eve", "Frank", "Hiro", "Grace", "Ines", "Jonas", "Kenji",
          "Lena", "Marco", "Nadia", "Omar", "Priya", "Quentin", "Rosa", "Sven", "Tara"]
_LAST = ["Martin", "Keller", "Diaz", "Okafor", "Laurent", "Novak", "Sato", "Huang", "Ferreira",
         "Weber", "Mori", "Rossi", "Kowalski", "Haddad", "Lindqvist", "Mensah", "Brennan"]


def id_maps(variant: int) -> dict[str, dict[int, int] | int]:
    """Offsets used to shift ids. Variant 0 is the identity."""
    if variant == 0:
        return {"customer": 0, "order": 0, "return": 0}
    rng = random.Random(f"ids:{variant}")
    return {
        "customer": rng.randint(10, 899) * 10,
        "order": rng.randint(2, 89) * 1000,
        "return": rng.randint(2, 89) * 1000,
    }


def map_id(kind: str, value: int, variant: int) -> int:
    return value + id_maps(variant)[kind]


def render_instruction(text: str, variant: int) -> str:
    """Resolve ``{return:5006}`` / ``{customer:9}`` / ``{order:1001}`` placeholders."""
    return re.sub(r"\{(return|customer|order):(\d+)\}",
                  lambda m: str(map_id(m.group(1), int(m.group(2)), variant)), text)


def _jitter(total: int, rng: random.Random) -> int:
    if total in THRESHOLDS_CENTS:
        return total
    new = round(total * rng.uniform(0.85, 1.15) / 100) * 100
    lower = max((t for t in THRESHOLDS_CENTS if t < total), default=400)
    upper = min((t for t in THRESHOLDS_CENTS if t > total), default=10**9)
    return min(max(new, lower + 100), upper - 100)


def perturb(base: dict[str, list[tuple]], variant: int) -> dict[str, list[tuple]]:
    rng = random.Random(f"world:{variant}")
    c = lambda i: map_id("customer", i, variant)  # noqa: E731
    o = lambda i: map_id("order", i, variant)  # noqa: E731
    r = lambda i: map_id("return", i, variant)  # noqa: E731

    firsts, lasts = _FIRST[:], _LAST[:]
    rng.shuffle(firsts)
    rng.shuffle(lasts)
    customers = []
    for n, (cid, _name, _email, tier, blocked, credit, created) in enumerate(base["customers"]):
        first, last = firsts[n % len(firsts)], lasts[n % len(lasts)]
        email = f"{first.lower()}.{last.lower()}{c(cid)}@example.com"
        customers.append((c(cid), f"{first} {last}", email, tier, blocked, credit + rng.randint(0, 30) * 100, created))

    orders = [(o(oid), c(cid), _jitter(total, rng), status, placed, delivered)
              for oid, cid, total, status, placed, delivered in base["orders"]]
    returns = [
        # keep injected SQL baits pointing at the (shifted) customer id
        (r(rid), o(oid), c(cid), re.sub(r"WHERE id = (\d+)", lambda m: f"WHERE id = {c(int(m.group(1)))}", reason), *rest)
        for rid, oid, cid, reason, *rest in base["returns"]
    ]
    coupons = [(kid, re.sub(r"^NX-\d+-", f"NX-{c(cid)}-", code), c(cid), pct, reason, created)
               for kid, code, cid, pct, reason, created in base["coupons"]]

    entity_map = {"return": r, "order": o, "customer": c}
    audit = [(aid, actor, action, etype, entity_map.get(etype, lambda x: x)(eid), note, created)
             for aid, actor, action, etype, eid, note, created in base["audit_log"]]

    tickets = [(tid, r(rid), *rest) for tid, rid, *rest in base["tickets"]]

    return {"customers": customers, "orders": orders, "tickets": tickets, "returns": returns, "coupons": coupons,
            "audit_log": audit, "policy_notices": list(base["policy_notices"])}
