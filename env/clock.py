"""Frozen simulation clock.

Nothing in the environment or the verifier may call ``datetime.now()``.
Every time-dependent rule ("last 30 days", "return window") is evaluated
against ``NOW`` so episodes are bit-for-bit reproducible.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)

_FMT = "%Y-%m-%dT%H:%M:%SZ"


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(_FMT)


def parse(value: str) -> datetime:
    return datetime.strptime(value, _FMT).replace(tzinfo=timezone.utc)


def now_iso() -> str:
    return iso(NOW)


def ago(days: int = 0, hours: int = 0) -> str:
    """ISO timestamp ``days``/``hours`` before ``NOW`` (used by the seed)."""
    return iso(NOW - timedelta(days=days, hours=hours))
