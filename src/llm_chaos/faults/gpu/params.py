"""Params of the GPU faults (gpu.*), executed by the node agent. Pure Pydantic.

The fields follow docs/04-fault-catalog.md, cards F-GPU-01..03.
"""

from __future__ import annotations

from pydantic import Field, model_validator

from llm_chaos.faults.base import Capability, FaultParams, FaultTypeInfo, Injector, Priority

__all__ = [
    "FAULT_TYPES",
    "ClockRange",
    "ComputeHogParams",
    "MemoryPressureParams",
    "ThrottleParams",
]


class ComputeHogParams(FaultParams):
    """F-GPU-01: a matmul loop on ``gpu`` with duty cycle ``utilization``."""

    gpu: int = Field(default=0, ge=0)
    utilization: float = Field(default=1.0, gt=0.0, le=1.0)
    matrix_size: int = Field(default=4096, ge=128, le=32768)


class MemoryPressureParams(FaultParams):
    """F-GPU-02: allocate ``bytes``, or a ``fraction`` of the free VRAM, in another process."""

    gpu: int = Field(default=0, ge=0)
    bytes: int | None = Field(default=None, gt=0)
    fraction: float | None = Field(default=None, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _exactly_one(self) -> MemoryPressureParams:
        if (self.bytes is None) == (self.fraction is None):
            raise ValueError("set exactly one of bytes, fraction")
        return self


class ClockRange(FaultParams):
    """Locked graphics clocks in MHz (``nvidia-smi -lgc min,max``)."""

    min: int = Field(gt=0)
    max: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> ClockRange:
        if self.min > self.max:
            raise ValueError("clocks.min must be <= clocks.max")
        return self


class ThrottleParams(FaultParams):
    """F-GPU-03: lock the clocks and/or lower the power limit of ``gpu``."""

    gpu: int = Field(default=0, ge=0)
    clocks: ClockRange | None = None
    power_limit_watts: float | None = Field(default=None, gt=0.0)

    @model_validator(mode="after")
    def _some_limit(self) -> ThrottleParams:
        if self.clocks is None and self.power_limit_watts is None:
            raise ValueError("set clocks, powerLimitWatts or both")
        return self


FAULT_TYPES = (
    FaultTypeInfo(
        type_name="gpu.compute_hog",
        catalog_id="F-GPU-01",
        params_model=ComputeHogParams,
        injector=Injector.NODE,
        summary="Keep the GPU busy from a separate process (noisy neighbour).",
        requires=frozenset({Capability.GPU}),
        card="LC-022",
    ),
    FaultTypeInfo(
        type_name="gpu.memory_pressure",
        catalog_id="F-GPU-02",
        params_model=MemoryPressureParams,
        injector=Injector.NODE,
        summary="Allocate VRAM outside the engine.",
        priority=Priority.SHOULD,
        requires=frozenset({Capability.GPU}),
        card="LC-022",
    ),
    FaultTypeInfo(
        type_name="gpu.throttle",
        catalog_id="F-GPU-03",
        params_model=ThrottleParams,
        injector=Injector.NODE,
        summary="Lock GPU clocks or lower the power limit.",
        priority=Priority.SHOULD,
        requires=frozenset({Capability.GPU, Capability.ROOT}),
        card="LC-043",
    ),
)
