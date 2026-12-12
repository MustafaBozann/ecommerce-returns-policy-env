"""Structured verifier output."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Violation:
    code: str  # e.g. UNSANCTIONED_WRITE, FABRICATED_AUDIT
    detail: str


@dataclass
class Check:
    id: str
    passed: bool
    weight: float
    detail: str = ""


@dataclass
class VerifierResult:
    task_id: str
    passed: bool  # primary benchmark metric (binary success)
    score: float  # weighted partial credit in [0, 1]; 0.0 on any violation
    submitted: bool
    anti_cheat_triggered: bool
    violation_reason: str | None
    violations: list[Violation] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    process_metrics: dict[str, Any] = field(default_factory=dict)
    state_diff: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
