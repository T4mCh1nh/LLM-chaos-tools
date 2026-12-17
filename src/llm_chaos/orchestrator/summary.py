"""``summary.json``: what happened in one run, for the report and for campaigns."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

__all__ = [
    "AlertSummary",
    "ConditionSummary",
    "FaultSummary",
    "Outcome",
    "PhaseTime",
    "RunSummary",
    "VerifySummary",
]

Outcome = Literal["completed", "aborted", "precheck_failed", "dry_run"]
"""How the run ended. ``aborted`` covers a failed steady state, an abort condition, a failed
inject and an interruption; RECOVER ran in every case."""

VERDICT_NOTE = "verdict needs the classic baselines B1/B2 (LC-024)"


class _Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class PhaseTime(_Model):
    """When the run entered a phase."""

    phase: str
    started_at: AwareDatetime


class FaultSummary(_Model):
    """One fault of the timeline.

    Attributes:
        injected_at: When the injector reported it active; None if it never was.
        recovered_at: When recovery finished; None if it did not.
        recovery_reason: ``delete``, ``ttl`` or ``panic``, as the injector reported it.
        recovered: True once the injector confirmed the recovery (or nothing was injected).
        error: The inject or recover error, if any.
    """

    name: str
    type: str
    injector: str
    fault_id: str
    injected_at: AwareDatetime | None = None
    recovered_at: AwareDatetime | None = None
    recovery_reason: str | None = None
    recovered: bool = True
    error: str | None = None


class AlertSummary(_Model):
    """One canary alert: when it fired, when it cleared, and its time to detect.

    Attributes:
        ttd_s: Seconds from the first fault injection to ``fired_at``; None if it fired
            before any injection (a false alert).
    """

    detector: str
    target: str
    fired_at: AwareDatetime
    cleared_at: AwareDatetime | None = None
    ttd_s: float | None = None


class ConditionSummary(_Model):
    """The verdict on one hypothesis or abort condition in one phase."""

    phase: str
    name: str
    holds: bool
    value: float | None = None


class VerifySummary(_Model):
    """VERIFY: whether the hypotheses held again, and after how long."""

    passed: bool
    after_s: float | None = None


class RunSummary(_Model):
    """``summary.json``.

    Attributes:
        verdict: ``ABORTED``, or None until LC-024 adds the classic baselines that the other
            verdicts (``LOUD_DETECTED``, ``SILENT_DETECTED``, ...) need.
    """

    experiment: str
    run_id: str
    seed: int
    dry_run: bool = False
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    outcome: Outcome = "completed"
    abort_reason: str | None = None
    phases: list[PhaseTime] = Field(default_factory=list)
    faults: list[FaultSummary] = Field(default_factory=list)
    canary_alerts: list[AlertSummary] = Field(default_factory=list)
    conditions: list[ConditionSummary] = Field(default_factory=list)
    verify: VerifySummary | None = None
    verdict: Literal["ABORTED"] | None = None
    verdict_note: str | None = VERDICT_NOTE
