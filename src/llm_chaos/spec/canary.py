"""``spec.load``, ``spec.canary`` and the conditions of ``steadyState`` and ``abort`` (docs/06)."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, model_validator

from llm_chaos.spec.base import HttpUrlStr, PositiveDuration, SpecModel

__all__ = [
    "Burst",
    "CanaryBudget",
    "CanarySpec",
    "Condition",
    "CusumDetector",
    "CusumParams",
    "Detector",
    "EwmaDetector",
    "EwmaParams",
    "LoadSpec",
    "ProbeKind",
    "ProbeSetRef",
    "Signal",
    "ThresholdDetector",
    "ThresholdParams",
]


class Burst(SpecModel):
    """On/off phases of the ``burst`` load pattern."""

    on: PositiveDuration
    off: PositiveDuration
    multiplier: float = Field(gt=1.0)


class LoadSpec(SpecModel):
    """Background traffic during the experiment."""

    pattern: Literal["constant", "poisson", "burst"] = "poisson"
    rps: float = Field(default=2.0, gt=0.0)
    burst: Burst | None = None
    dataset: str = Field(default="builtin:chat-mix-small", min_length=1)
    system_prompt: str | None = None
    max_tokens: int = Field(default=128, ge=1)
    stream: bool = True
    capture_reference: bool = False

    @model_validator(mode="after")
    def _burst_matches_pattern(self) -> LoadSpec:
        if (self.pattern == "burst") != (self.burst is not None):
            raise ValueError("burst is required with pattern burst, and only then")
        return self


class ProbeKind(StrEnum):
    """Canary probe kinds C-01..C-05 (docs/05-canary-detection.md)."""

    GOLDEN_EXACT = "golden_exact"
    LOGPROB_FINGERPRINT = "logprob_fingerprint"
    PREFIX_DIFFERENTIAL = "prefix_differential"
    CROSS_REPLICA = "cross_replica"
    ECHO_CHECKSUM = "echo_checksum"


class Signal(StrEnum):
    """Canary signals that detectors and conditions read."""

    PASS_RATIO = "pass_ratio"
    LOGPROB_DRIFT = "logprob_drift"
    PREFIX_DIVERGENCE = "prefix_divergence"
    REPLICA_DISAGREEMENT = "replica_disagreement"


class ProbeSetRef(SpecModel):
    """Use the records of kind ``kind`` from the probe set at ``ref`` every ``interval``."""

    ref: str = Field(min_length=1)
    kind: ProbeKind
    interval: PositiveDuration


class _Bound(SpecModel):
    above: float | None = None
    below: float | None = None

    @model_validator(mode="after")
    def _exactly_one_bound(self) -> _Bound:
        if (self.above is None) == (self.below is None):
            raise ValueError("set exactly one of above, below")
        return self


class ThresholdParams(_Bound):
    """Alert when the signal is above or below a bound."""


class EwmaParams(_Bound):
    """Alert when the exponentially weighted mean crosses a bound."""

    alpha: float = Field(gt=0.0, le=1.0)


class CusumParams(SpecModel):
    """Alert when the cumulative sum of shifts beyond ``k`` exceeds ``h``."""

    k: float = Field(ge=0.0)
    h: float = Field(gt=0.0)


class _DetectorBase(SpecModel):
    name: str = Field(min_length=1)
    signal: Signal
    for_: PositiveDuration | None = Field(default=None, alias="for")


class ThresholdDetector(_DetectorBase):
    """A ``threshold`` detector."""

    kind: Literal["threshold"]
    params: ThresholdParams


class EwmaDetector(_DetectorBase):
    """An ``ewma`` detector."""

    kind: Literal["ewma"]
    params: EwmaParams


class CusumDetector(_DetectorBase):
    """A ``cusum`` detector."""

    kind: Literal["cusum"]
    params: CusumParams


Detector = Annotated[ThresholdDetector | EwmaDetector | CusumDetector, Field(discriminator="kind")]
"""One detector, selected by ``kind``."""


class CanaryBudget(SpecModel):
    """Caps on what the canary may spend."""

    max_tokens_per_minute: int | None = Field(default=None, ge=1)


class CanarySpec(SpecModel):
    """The canary: which probes run, how they reach the engine, and which detectors alert."""

    mode: Literal["embedded", "external"] = "embedded"
    url: HttpUrlStr | None = None
    via: Literal["proxy", "engine"] = "proxy"
    hot_prefixes: list[str] = Field(default_factory=list)
    probe_sets: list[ProbeSetRef] = Field(default_factory=list)
    detectors: list[Detector] = Field(default_factory=list)
    budget: CanaryBudget = CanaryBudget()

    @model_validator(mode="after")
    def _mode_rules(self) -> CanarySpec:
        if (self.mode == "external") != (self.url is not None):
            raise ValueError("url is required with mode external, and only then")
        if self.mode == "embedded" and not self.probe_sets:
            raise ValueError("an embedded canary needs at least one probe set")
        names = [d.name for d in self.detectors]
        if len(names) != len(set(names)):
            raise ValueError("detector names must be unique")
        return self


class Condition(SpecModel):
    """A steady-state hypothesis or an abort condition.

    It reads exactly one of a canary signal or a PromQL query, and compares it with ``value``.
    """

    name: str = Field(min_length=1)
    canary: Signal | None = None
    promql: str | None = Field(default=None, min_length=1)
    op: Literal["<", "<=", ">", ">=", "==", "!="]
    value: float
    for_: PositiveDuration | None = Field(default=None, alias="for")

    @model_validator(mode="after")
    def _exactly_one_source(self) -> Condition:
        if (self.canary is None) == (self.promql is None):
            raise ValueError("set exactly one of canary, promql")
        return self
