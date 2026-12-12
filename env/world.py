"""One entry point for "which world does this task run in?".

Hand-written tasks (v1-v3, ``tasks/tasks.json``) share the seed world of ``env/seed.py``.
Generated tasks (v4, ``env/v4gen.py``) each build their own world per variant. The simulator,
the anti-cheat replay and the verifier all go through here, so they always agree.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from env import v4gen
from env.seed import build_database, populate


def all_tasks() -> dict[str, dict[str, Any]]:
    """Every task id: the static ones plus v4 stubs (materialised per variant on reset)."""
    from env.simulator import load_tasks

    return {**load_tasks(), **{tid: v4gen.stub(tid) for tid in v4gen.TASK_IDS}}


def materialize(stub: dict[str, Any], variant: int) -> dict[str, Any]:
    """The concrete task for a variant (generated tasks get their instruction, budget, events here)."""
    if stub.get("generator") == "v4":
        return v4gen.generate(stub["id"], variant).task
    return stub


def build_world(task: dict[str, Any], variant: int) -> sqlite3.Connection:
    if task.get("generator") == "v4":
        return populate(v4gen.generate(task["id"], variant).data)
    return build_database(variant)
