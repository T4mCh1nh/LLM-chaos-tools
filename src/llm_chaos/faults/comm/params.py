"""Params of the communication faults (comm.*), executed inside the vLLM workers. Pure Pydantic.

The fields follow docs/04-fault-catalog.md, cards F-COM-01..03. This module keeps the numpy-only
row of the layering table even though the executors next to it may import torch.
"""

from __future__ import annotations

from pydantic import Field

from llm_chaos.durations import Duration
from llm_chaos.faults.base import Capability, FaultParams, FaultTypeInfo, Injector, Priority
from llm_chaos.faults.common import BitName, BitSpec, Probability, RankSelection

__all__ = [
    "FAULT_TYPES",
    "AllreduceCorruptParams",
    "AllreduceDelayParams",
    "StragglerParams",
]


class StragglerParams(FaultParams):
    """F-COM-01: ``ranks`` sleep ``delay`` before each step with ``probability``."""

    ranks: RankSelection
    delay: Duration
    probability: Probability = 1.0


class AllreduceDelayParams(FaultParams):
    """F-COM-02: delay the tensor-parallel all-reduce on ``ranks`` (needs eager mode)."""

    ranks: RankSelection
    delay: Duration
    probability: Probability = 1.0


class AllreduceCorruptParams(FaultParams):
    """F-COM-03 (Could): flip bits in the all-reduce output on ``ranks`` (needs eager mode)."""

    ranks: RankSelection
    elements: int = Field(default=1, ge=1)
    bit: BitSpec = BitName.EXPONENT_MSB
    probability: Probability = 1.0


_TP = frozenset({Capability.GPU, Capability.TENSOR_PARALLEL})

FAULT_TYPES = (
    FaultTypeInfo(
        type_name="comm.straggler",
        catalog_id="F-COM-01",
        params_model=StragglerParams,
        injector=Injector.ENGINE,
        summary="Slow one tensor-parallel rank before every step.",
        priority=Priority.SHOULD,
        requires=_TP,
        card="LC-042",
    ),
    FaultTypeInfo(
        type_name="comm.allreduce_delay",
        catalog_id="F-COM-02",
        params_model=AllreduceDelayParams,
        injector=Injector.ENGINE,
        summary="Delay the tensor-parallel all-reduce (needs --enforce-eager).",
        priority=Priority.SHOULD,
        requires=_TP | {Capability.EAGER},
        card="LC-042",
    ),
    FaultTypeInfo(
        type_name="comm.allreduce_corrupt",
        catalog_id="F-COM-03",
        params_model=AllreduceCorruptParams,
        injector=Injector.ENGINE,
        summary="Corrupt the all-reduce output on one rank (needs --enforce-eager).",
        priority=Priority.COULD,
        requires=_TP | {Capability.EAGER},
    ),
)
