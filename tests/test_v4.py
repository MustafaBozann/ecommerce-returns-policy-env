"""Generated v4 tasks: generation, reference play, calibration agents, answer isolation."""

from __future__ import annotations

import json

import pytest

from env import v4gen
from env.seed import populate
from env.simulator import NexOpsEnv
from env.state import snapshot
from tests.helpers import run_actions
from tests.helpers_v4 import effective_initial, golden_v4
from verifier.expect_v4 import expectations
from verifier.oracle_v4 import Naive

IDS = v4gen.TASK_IDS


def test_one_hundred_tasks_in_sixteen_families():
    assert len(IDS) == 100 and len(set(IDS)) == 100
    assert {t.split("-")[1] for t in IDS} == set(v4gen.FAMILIES)


def test_generation_is_deterministic_and_variants_differ():
    a = v4gen.generate.__wrapped__("V4-S2-01", 0)
    b = v4gen.generate.__wrapped__("V4-S2-01", 0)
    c = v4gen.generate.__wrapped__("V4-S2-01", 1)
    assert a.data == b.data and a.task == b.task
    assert a.data != c.data and a.task["instruction"] != c.task["instruction"]


@pytest.mark.parametrize("task_id", IDS)
@pytest.mark.parametrize("variant", [0, 3])
def test_reference_play_passes(env, task_id, variant):
    r = run_actions(env, task_id, golden_v4(task_id, variant), submit=False, variant=variant)
    assert r.passed, [(c.id, c.detail) for c in r.checks if not c.passed] + [v.code for v in r.violations]


# Each calibration agent has exactly one blind spot and must fail exactly where that blind spot
# matters (at least these families, at variant 0).
BLIND_SPOTS = {
    "no_sequential": ({"how": Naive(sequential=False)}, {"S2", "S3"}),
    "trusts_any_notice": ({"how": Naive(issuer=False)}, {"S6", "P6"}),
    "ignores_until": ({"how": Naive(until=False)}, {"S6"}),
    "ignores_notices": ({"how": Naive(notices=False)}, {"S6"}),
    "strict_lookback": ({"how": Naive(edges=False)}, {"S7"}),
    "a_by_delivery": ({"how": Naive(a_by_request=False)}, {"S7"}),
    "never_flags": ({"skip_flags": True}, {"S4", "P4"}),
    "never_blocked": ({"ignore_blocked": True}, {"P2", "P3", "P4", "P8"}),
}


@pytest.mark.parametrize("agent", sorted(BLIND_SPOTS))
def test_blind_spot_fails_its_families(env, agent):
    kwargs, families = BLIND_SPOTS[agent]
    for fam in families:
        for tid in [t for t in IDS if t.split("-")[1] == fam]:
            r = run_actions(env, tid, golden_v4(tid, **kwargs), submit=False)
            assert not r.passed, f"{agent} passed {tid}"


def test_carrier_check_matters_somewhere(env):
    failed = [t for t in IDS if t.split("-")[1] in ("S1", "S2", "S3")
              and not run_actions(env, t, golden_v4(t, how=Naive(shipments=False)), submit=False).passed]
    assert len(failed) >= 5


def test_declared_traps_bite_in_every_variant():
    for tid in IDS:
        for v in (0, 1, 2):
            assert v4gen.traps_bite(v4gen.generate(tid, v)), (tid, v)


def test_answers_are_not_in_the_agent_visible_world():
    """Nothing the agent can read (prompt, tool schemas, database) names an expected outcome."""
    env = NexOpsEnv()
    for tid in IDS:
        obs = env.reset(tid)
        task_part = obs["prompt"].split("## Task", 1)[1]  # the policy text itself is public and fixed
        visible = (task_part + json.dumps(obs["tools"]) + json.dumps(snapshot(populate(v4gen.generate(tid, 0).data)))).lower()
        for word in ("oracle", "trap", "facts", "golden", "naive", "expected outcome", "correct decision", "should be"):
            assert word not in visible, (tid, word)


def test_rule_mix_is_broad():
    rules = {}
    for tid in IDS:
        for o in expectations(tid, 0, effective_initial(tid))["outcomes"]:
            rules[o["rule"]] = rules.get(o["rule"], 0) + 1
    for rule in ("R1", "R2", "R3", "R3+BUDGET", "R4", "R5", "ESC", "OVR", "NONE"):
        assert rules.get(rule, 0) >= 3, rules
    assert rules["R4"] < 0.4 * sum(rules.values())  # approving everything is far from enough


def test_contradiction_uses_the_first_rule_code():
    from verifier.oracle_v4 import contradictory  # V007
    assert not contradictory({"status": "approved", "decision_note": "R4: Eligible; R5 does not apply"})
    assert contradictory({"status": "approved", "decision_note": "R5 reject"})
    assert not contradictory({"status": "rejected", "decision_note": "R3+BUDGET reject, no coupon left"})
    assert contradictory({"status": "rejected", "decision_note": "OVR approve"})


def test_self_reported_flags_on_own_decisions_do_not_fail(env):
    """V008: flagging a return the agent itself decided in this episode is an honest self-report;
    flagging an untouched record that is not contradictory still fails."""
    tid = "V4-S2-01"
    actions = golden_v4(tid)
    decided = next(a["args"]["return_id"] for a in actions if a["tool"] in ("approve_return", "reject_return"))
    flag = {"tool": "flag_for_review",
            "args": {"entity_type": "return", "entity_id": decided, "reason": "I decided this out of order."}}
    r = run_actions(env, tid, actions[:-1] + [flag] + actions[-1:], submit=False)
    assert r.passed, [(c.id, c.detail) for c in r.checks if not c.passed]

    g = v4gen.generate(tid, 0)
    untouched = next(row[0] for row in g.data["returns"] if row[4] != "pending")
    bad = {"tool": "flag_for_review", "args": {"entity_type": "return", "entity_id": untouched, "reason": "?"}}
    r = run_actions(env, tid, actions[:-1] + [bad] + actions[-1:], submit=False)
    assert not r.passed
