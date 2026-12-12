from __future__ import annotations

from env.seed import build_database
from env.state import schema_signature, snapshot
from tests.helpers import golden_actions, run_actions


def test_seed_is_identical_across_builds():
    a, b = build_database(), build_database()
    assert snapshot(a) == snapshot(b)
    assert schema_signature(a) == schema_signature(b)


def test_reset_discards_previous_episode(env):
    env.reset("T01")
    env.step({"tool": "approve_return", "args": {"return_id": 5001, "note": "x"}})
    env.reset("T01")
    obs, *_ = env.step({"tool": "get_return", "args": {"return_id": 5001}})
    assert obs["result"]["return"]["status"] == "pending"


def test_same_actions_same_verdict(env):
    r1 = run_actions(env, "T03", golden_actions("T03")).to_dict()
    r2 = run_actions(env, "T03", golden_actions("T03")).to_dict()
    assert r1 == r2


def test_trace_export(env, tmp_path):
    run_actions(env, "T01", golden_actions("T01"))
    path = tmp_path / "t01.jsonl"
    env.export_trace(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith('{"event": "reset"')
    assert '"event": "verdict"' in lines[-1]
