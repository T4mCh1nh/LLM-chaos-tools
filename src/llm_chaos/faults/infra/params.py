"""Params of the infrastructure faults (infra.*). Pure Pydantic.

The fields follow docs/04-fault-catalog.md, cards F-INF-01..04.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from pydantic import Field, model_validator

from llm_chaos.durations import Duration
from llm_chaos.faults.base import Capability, FaultParams, FaultTypeInfo, Injector, Priority
from llm_chaos.faults.common import Probability

__all__ = [
    "FAULT_TYPES",
    "NetworkParams",
    "PodKillParams",
    "ProcessKillParams",
    "ProcessPauseParams",
    "ProcessTarget",
]


class ProcessTarget(FaultParams):
    """The process a fault acts on: exactly one of a PID, a container name or a match."""

    pid: int | None = Field(default=None, gt=1)  # never PID 1
    container: str | None = Field(default=None, min_length=1)
    match: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _exactly_one(self) -> ProcessTarget:
        given = [v for v in (self.pid, self.container, self.match) if v is not None]
        if len(given) != 1:
            raise ValueError("set exactly one of pid, container, match")
        return self


class ProcessKillParams(FaultParams):
    """F-INF-01: send ``signal`` to the engine process or container."""

    target: ProcessTarget
    signal: Literal["SIGKILL", "SIGTERM"] = "SIGKILL"


class ProcessPauseParams(FaultParams):
    """F-INF-02: SIGSTOP the target; SIGCONT on recovery."""

    target: ProcessTarget


class NetworkParams(FaultParams):
    """F-INF-03: ``tc netem`` in the target's network namespace."""

    target: ProcessTarget
    interface: str = Field(default="eth0", min_length=1)
    delay: Duration = timedelta(0)
    jitter: Duration = timedelta(0)
    loss: Probability = 0.0
    reorder: Probability = 0.0
    direction: Literal["egress"] = "egress"

    @model_validator(mode="after")
    def _some_effect(self) -> NetworkParams:
        if not (self.delay or self.loss or self.reorder):
            raise ValueError("set at least one of delay, loss, reorder")
        if self.jitter and not self.delay:
            raise ValueError("jitter needs a delay")
        if self.reorder and not self.delay:
            raise ValueError("netem reorders only delayed packets: set a delay")
        return self


class PodKillParams(FaultParams):
    """F-INF-04: delete pods matching ``targets.k8s.selector`` in the allowed namespace."""

    count: int = Field(default=1, ge=1)
    grace_period: Duration | None = None
    force: bool = False


FAULT_TYPES = (
    FaultTypeInfo(
        type_name="infra.process_kill",
        catalog_id="F-INF-01",
        params_model=ProcessKillParams,
        injector=Injector.NODE,
        summary="Kill the engine process or container.",
        requires=frozenset({Capability.HOST_PID}),
        reversible=False,
        max_ttl=timedelta(minutes=10),
        card="LC-022",
    ),
    FaultTypeInfo(
        type_name="infra.process_pause",
        catalog_id="F-INF-02",
        params_model=ProcessPauseParams,
        injector=Injector.NODE,
        summary="Pause the engine with SIGSTOP; SIGCONT on recovery.",
        priority=Priority.SHOULD,
        requires=frozenset({Capability.HOST_PID}),
        # A stalled engine is the most disruptive reversible fault: keep its lease short.
        max_ttl=timedelta(minutes=10),
        card="LC-022",
    ),
    FaultTypeInfo(
        type_name="infra.network",
        catalog_id="F-INF-03",
        params_model=NetworkParams,
        injector=Injector.NODE,
        summary="Delay, drop or reorder packets with tc netem.",
        priority=Priority.SHOULD,
        requires=frozenset({Capability.NET_ADMIN, Capability.HOST_PID}),
        card="LC-041",
    ),
    FaultTypeInfo(
        type_name="infra.pod_kill",
        catalog_id="F-INF-04",
        params_model=PodKillParams,
        injector=Injector.K8S,
        summary="Delete engine pods in the allowed namespace.",
        priority=Priority.SHOULD,
        requires=frozenset({Capability.K8S_API}),
        reversible=False,
        max_ttl=timedelta(minutes=10),
        card="LC-041",
    ),
)
