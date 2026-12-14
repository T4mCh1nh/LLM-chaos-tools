"""The experiment spec ``llmchaos.dev/v1alpha1`` as Pydantic models (docs/06-experiment-spec.md).

These models check the structure and the rules local to one object. The rules that span the
spec (an injector needs its control endpoint, fault params against the registry, ...) are in
``llm_chaos.spec.checks`` and run in :func:`llm_chaos.spec.parse_experiment`.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from pydantic import Field, JsonValue

from llm_chaos.durations import Duration
from llm_chaos.faults.registry import Injector
from llm_chaos.spec.base import DnsLabel, PositiveDuration, SpecModel
from llm_chaos.spec.canary import CanarySpec, Condition, LoadSpec
from llm_chaos.spec.targets import Targets

__all__ = [
    "API_VERSION",
    "Experiment",
    "ExperimentSpec",
    "FaultStep",
    "Metadata",
    "RecoverySpec",
    "Repeat",
    "ReportSpec",
    "Snapshot",
    "SteadyState",
]

API_VERSION = "llmchaos.dev/v1alpha1"


class Metadata(SpecModel):
    """Name, description and labels of an experiment."""

    name: DnsLabel
    description: str = ""
    labels: dict[str, str] = Field(default_factory=dict)


class SteadyState(SpecModel):
    """The window in which the hypotheses must hold before anything is injected."""

    duration: PositiveDuration = timedelta(seconds=60)
    eval_interval: PositiveDuration = timedelta(seconds=5)
    hypotheses: list[Condition] = Field(min_length=1)


class Repeat(SpecModel):
    """Repeat a fault ``count`` times, ``every`` apart (orchestrator v2, LC-044)."""

    count: int = Field(ge=1)
    every: PositiveDuration


class FaultStep(SpecModel):
    """One fault on the experiment timeline.

    ``params`` holds the raw params as written; :func:`parse_experiment` validates them against
    the params model registered for ``type`` and replaces them with the resolved values
    (defaults filled in).
    """

    name: DnsLabel
    type: str = Field(min_length=1)
    injector: Injector
    start: Duration
    duration: PositiveDuration | None = None
    ttl: PositiveDuration
    params: dict[str, JsonValue] = Field(default_factory=dict)
    repeat: Repeat | None = None


class RecoverySpec(SpecModel):
    """What happens after every fault is recovered."""

    actions: list[Literal["reset_prefix_cache", "restart_engine"]] = Field(default_factory=list)
    verify: PositiveDuration = timedelta(seconds=60)


class Snapshot(SpecModel):
    """A Prometheus range query saved into the run directory."""

    name: str = Field(min_length=1)
    promql: str = Field(min_length=1)


ReportFormat = Literal["html", "json"]


def _default_formats() -> list[ReportFormat]:
    return ["html", "json"]


class ReportSpec(SpecModel):
    """Which report files to write. An empty ``snapshot`` list means the built-in set."""

    formats: list[ReportFormat] = Field(default_factory=_default_formats)
    snapshot: list[Snapshot] = Field(default_factory=list)


class ExperimentSpec(SpecModel):
    """The ``spec`` section of an experiment."""

    seed: int | None = Field(default=None, ge=0, description="Generated and recorded when missing.")
    targets: Targets
    load: LoadSpec | None = None
    canary: CanarySpec | None = None
    steady_state: SteadyState
    faults: list[FaultStep] = Field(min_length=1)
    abort: list[Condition] = Field(default_factory=list)
    recovery: RecoverySpec = RecoverySpec()
    report: ReportSpec = ReportSpec()


class Experiment(SpecModel):
    """A whole experiment file."""

    api_version: Literal["llmchaos.dev/v1alpha1"]
    kind: Literal["Experiment"]
    metadata: Metadata
    spec: ExperimentSpec
