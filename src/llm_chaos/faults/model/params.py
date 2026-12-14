"""Params of the model-state faults (model.*), executed inside the vLLM workers. Pure Pydantic.

The fields follow docs/04-fault-catalog.md, cards F-MDL-01..04. This module keeps the numpy-only
row of the layering table even though the executors next to it may import torch.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from llm_chaos.durations import Duration
from llm_chaos.faults.base import Capability, FaultParams, FaultTypeInfo, Injector, Priority
from llm_chaos.faults.common import (
    BitName,
    BitSpec,
    LayerSelection,
    Probability,
    RankSelection,
    TargetRequests,
)

__all__ = [
    "FAULT_TYPES",
    "ActivationNoiseParams",
    "KvBitflipParams",
    "KvBlockSelection",
    "PrefixBlockSelection",
    "PrefixCacheCorruptParams",
    "WeightBitflipParams",
]


class WeightBitflipParams(FaultParams):
    """F-MDL-01: XOR one bit in ``elements`` seeded positions of a weight tensor."""

    parameter: str = Field(min_length=1)  # exact name or glob over named_parameters()
    elements: int = Field(default=1, ge=1, le=1_000_000)
    bit: BitSpec = BitName.EXPONENT_MSB
    ranks: RankSelection = "all"


class KvBlockSelection(FaultParams):
    """Which KV blocks to hit: ``count`` random blocks of running requests, or explicit ``ids``."""

    count: int | None = Field(default=None, ge=1)
    ids: list[int] | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _exactly_one(self) -> KvBlockSelection:
        if (self.count is None) == (self.ids is None):
            raise ValueError("set exactly one of count, ids")
        return self


class KvBitflipParams(FaultParams):
    """F-MDL-02: flip bits in KV blocks owned by running requests."""

    layers: LayerSelection = "all"
    tensor: Literal["k", "v", "both"] = "both"
    blocks: KvBlockSelection
    elements_per_block: int = Field(default=1, ge=1)
    bit: BitSpec = BitName.EXPONENT_MSB
    target_requests: TargetRequests = TargetRequests.ANY
    mode: Literal["once", "periodic"] = "once"
    interval: Duration | None = None

    @model_validator(mode="after")
    def _interval_matches_mode(self) -> KvBitflipParams:
        if self.mode == "periodic" and not self.interval:
            raise ValueError("mode periodic needs a positive interval")
        if self.mode == "once" and self.interval is not None:
            raise ValueError("interval is only used with mode periodic")
        return self


class PrefixBlockSelection(FaultParams):
    """Which blocks of the prefix to corrupt: the first ``first`` full blocks."""

    first: int = Field(default=1, ge=1)


class PrefixCacheCorruptParams(FaultParams):
    """F-MDL-03: corrupt the cached KV blocks of a hot prefix."""

    prefix_file: str | None = Field(default=None, min_length=1)
    prefix_tokens: list[int] | None = Field(default=None, min_length=1)
    blocks: PrefixBlockSelection = PrefixBlockSelection()
    elements_per_block: int = Field(default=1, ge=1)
    bit: BitSpec = BitName.EXPONENT_MSB
    layers: LayerSelection = "all"
    plant: Literal["next_request", "send_seed_request"] = "next_request"

    @model_validator(mode="after")
    def _exactly_one_prefix(self) -> PrefixCacheCorruptParams:
        if (self.prefix_file is None) == (self.prefix_tokens is None):
            raise ValueError("set exactly one of prefixFile, prefixTokens")
        return self


class ActivationNoiseParams(FaultParams):
    """F-MDL-04 (Could): add noise to, or flip bits in, the outputs of selected modules."""

    modules: str = Field(min_length=1)  # glob over named_modules()
    kind: Literal["gaussian", "bitflip"] = "gaussian"
    std: float = Field(default=0.01, gt=0.0)
    bit: BitSpec = BitName.EXPONENT_MSB
    probability: Probability = 1.0


FAULT_TYPES = (
    FaultTypeInfo(
        type_name="model.weight_bitflip",
        catalog_id="F-MDL-01",
        params_model=WeightBitflipParams,
        injector=Injector.ENGINE,
        summary="Flip bits in a weight tensor; restored bit-exactly on recovery.",
        requires=frozenset({Capability.GPU}),
        card="LC-031",
    ),
    FaultTypeInfo(
        type_name="model.kv_bitflip",
        catalog_id="F-MDL-02",
        params_model=KvBitflipParams,
        injector=Injector.ENGINE,
        summary="Flip bits in the KV blocks of in-flight requests (transient).",
        requires=frozenset({Capability.GPU}),
        # Flips in finished requests cannot be undone; recovery stops further flips.
        reversible=False,
        card="LC-032",
    ),
    FaultTypeInfo(
        type_name="model.prefix_cache_corrupt",
        catalog_id="F-MDL-03",
        params_model=PrefixCacheCorruptParams,
        injector=Injector.ENGINE,
        summary="Poison the cached KV blocks of a shared prefix.",
        requires=frozenset({Capability.GPU, Capability.DEV_MODE}),
        # Cleaned by the reset_prefix_cache recovery action, not by restoring bits.
        reversible=False,
        card="LC-033",
    ),
    FaultTypeInfo(
        type_name="model.activation_noise",
        catalog_id="F-MDL-04",
        params_model=ActivationNoiseParams,
        injector=Injector.ENGINE,
        summary="Perturb module activations (needs --enforce-eager).",
        priority=Priority.COULD,
        requires=frozenset({Capability.GPU, Capability.EAGER}),
    ),
)
