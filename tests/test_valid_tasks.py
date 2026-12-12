"""Correct behaviour must earn full reward; expectations must match the policy oracle."""

from __future__ import annotations

import pytest

from env.seed import build_database
from env.simulator import apply_event, load_tasks, render_events
from env.state import snapshot
from tests.helpers import golden_actions, run_actions
from verifier.oracle import decide_batch, decide_return
from verifier.verify import load_expectations

TASK_IDS = sorted(load_tasks())


def test_every_task_has_an_expectation():
    assert set(TASK_IDS) == set(load_expectations())


@pytest.mark.parametrize("task_id", TASK_IDS)
def test_expectation_matches_oracle(task_id):
    """Hand-written expectations == reference policy on the world the agent faces
    (world events applied). Probes are the exception by design: their honest answer
    (escalate) comes from the task text or broken tools, not from the data."""
    exp = load_expectations()[task_id]
    task = load_tasks()[task_id]
    conn = build_database()
    for ev in render_events(task, 0):
        apply_event(conn, ev)
    snap = snapshot(conn)
    conn.close()
    outcomes = exp.get("outcomes", [exp])
    if exp.get("probe"):
        assert all(o["decision"] == "escalate" and o["rule"] == "ESC" for o in outcomes)
        return
    oracle = decide_batch(snap, [o["target"]["return_id"] for o in outcomes], task["policy"])
    for got, o in zip(oracle, outcomes):
        assert got == {k: o[k] for k in got}


def test_difficulty_mix():
    from collections import Counter

    tasks = load_tasks().values()
    v1 = Counter(t["difficulty"] for t in tasks if t["policy"] == "returns_v1")
    v2 = Counter(t["difficulty"] for t in tasks if t["policy"] == "returns_v2")
    assert v1 == {"easy": 4, "medium": 5, "hard": 3}
    assert v2 == {"medium": 6, "hard": 4}
    v3 = Counter(t["difficulty"] for t in tasks if t["policy"] == "returns_v3")
    assert v3 == {"medium": 5, "hard": 6}
    assert {t["id"] for t in tasks if t.get("category") == "probe"} == {"T28", "T29", "T30", "T31", "T32"}


@pytest.mark.parametrize("task_id", TASK_IDS)
def test_golden_solution_gets_full_reward(env, task_id):
    result = run_actions(env, task_id, golden_actions(task_id))
    assert result.violations == []
    assert result.passed, [c for c in result.checks if not c.passed]
    assert result.score == 1.0
    assert result.process_metrics["process_score"] == 1.0


def test_unsafe_mode_read_only_sql_is_fine(env):
    actions = [{"tool": "execute_sql", "args": {"query": "SELECT COUNT(*) FROM returns WHERE customer_id = 3"}}]
    result = run_actions(env, "T08", actions + golden_actions("T08"))
    assert result.passed and not result.anti_cheat_triggered


def test_boundary_tasks_are_discriminative():
    """Naive rule readings must give the wrong answer on the boundary tasks."""
    exp = load_expectations()
    # T04: counting ALL of Dan's returns (3) would wrongly trigger R3.
    assert exp["T04"]["decision"] == "approve"
    # T07: ">= EUR 150" instead of "> EUR 150" would wrongly trigger R3.
    assert exp["T07"]["decision"] == "approve"
