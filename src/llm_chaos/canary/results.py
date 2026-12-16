"""What a probe returns, and what the canary reports about itself."""

from __future__ import annotations

from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from llm_chaos.spec import ProbeKind

__all__ = ["AlertState", "CanaryStatus", "Detail", "Outcome", "ProbeResult", "ProbeSetStatus"]

Detail = str | int | float | bool | None
"""A value of ``ProbeResult.details``."""


class Outcome(StrEnum):
    """How a probe ended.

    ``pass`` and ``fail`` are content verdicts. ``error`` means no usable answer arrived
    (transport error, non-200 status); it is not a verdict and never counts in ``pass_ratio``,
    because canary verdicts must not depend on what classic monitoring already sees
    (AGENTS.md rule 5).
    """

    PASS = "pass"
    FAIL = "fail"
    ERROR = "error"


class _Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, frozen=True)


class ProbeResult(_Model):
    """One probe run: a line of ``canary.jsonl`` in the run directory.

    Attributes:
        probe_set: The probe set label, ``<file stem>/<kind>``.
        probe_id: The record ``id``.
        kind: The probe kind.
        target: Which engine or proxy answered (the label of every canary metric).
        outcome: pass, fail or error.
        ok: True only for ``pass``: the content was right.
        score: 1.0 for a pass, 0.0 otherwise. Distance-based probes (LC-020) put their
            distance here.
        details: Free-form facts for the report: expected and actual text, the reason of a
            fail or an error, the HTTP status.
        latency_s: Request time in seconds. Recorded, never judged.
        tokens: Tokens the request used, as the engine reported them.
        ts: When the probe finished (UTC).
    """

    probe_set: str
    probe_id: str
    kind: ProbeKind
    target: str
    outcome: Outcome
    ok: bool
    score: float
    details: dict[str, Detail] = Field(default_factory=dict)
    latency_s: float = Field(ge=0.0)
    tokens: int | None = None
    ts: AwareDatetime


class ProbeSetStatus(_Model):
    """Counters and the pass ratio of one probe set."""

    probe_set: str
    kind: ProbeKind
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    pass_ratio: float | None = None


class AlertState(_Model):
    """One detector: whether it fires and since when (UTC)."""

    detector: str
    signal: str
    firing: bool
    since: AwareDatetime | None = None


class CanaryStatus(_Model):
    """``GET /v1/canary/status`` of the canary service, and ``CanaryRunner.status()``.

    Attributes:
        target: The target label.
        signals: Current value of each signal some probe set produces; None while its window
            holds no verdict.
        alerts: Every configured detector.
        probe_sets: Per probe set counters since start.
    """

    target: str
    signals: dict[str, float | None]
    alerts: list[AlertState]
    probe_sets: list[ProbeSetStatus]
