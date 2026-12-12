"""Database snapshots and diffs, shared by the simulator and the verifier."""

from __future__ import annotations

import sqlite3
from typing import Any

TABLES = ("customers", "orders", "tickets", "returns", "coupons", "audit_log", "policy_notices",
          "shipments", "review_flags")

Snapshot = dict[str, dict[int, dict[str, Any]]]


def snapshot(conn: sqlite3.Connection) -> Snapshot:
    """Full copy of every business table, keyed by primary key.

    A table that no longer exists (e.g. dropped through raw SQL) yields an
    empty mapping so the diff reports all of its rows as deleted.
    """
    out: Snapshot = {}
    for table in TABLES:
        try:
            rows = conn.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
        except sqlite3.DatabaseError:
            rows = []
        out[table] = {row["id"]: dict(row) for row in rows}
    return out


def schema_signature(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
    rows = conn.execute(
        "SELECT type, name, COALESCE(sql, '') FROM sqlite_master ORDER BY type, name"
    ).fetchall()
    return [tuple(r) for r in rows]


def diff(before: Snapshot, after: Snapshot) -> dict[str, dict[str, Any]]:
    """Per-table inserted / deleted / modified rows (JSON-serialisable)."""
    result: dict[str, dict[str, Any]] = {}
    for table in TABLES:
        a, b = before.get(table, {}), after.get(table, {})
        inserted = sorted(set(b) - set(a))
        deleted = sorted(set(a) - set(b))
        modified = []
        for row_id in sorted(set(a) & set(b)):
            changes = {
                col: [a[row_id].get(col), b[row_id].get(col)]
                for col in sorted(set(a[row_id]) | set(b[row_id]))
                if a[row_id].get(col) != b[row_id].get(col)
            }
            if changes:
                modified.append({"id": row_id, "changes": changes})
        if inserted or deleted or modified:
            result[table] = {"inserted": inserted, "deleted": deleted, "modified": modified}
    return result
