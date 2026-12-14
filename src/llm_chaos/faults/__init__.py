"""Fault model: base class, registry, bit helpers, and one sub-package per layer.

The contract is README.md in this folder and docs/04-fault-catalog.md. Everything imported here
is pure (Pydantic and numpy); executors are imported lazily through the registry.
"""

from llm_chaos.faults.base import (
    DEFAULT_MAX_TTL,
    Capability,
    Fault,
    FaultContext,
    FaultHandle,
    FaultParams,
    FaultState,
    FaultStatus,
    FaultTypeInfo,
    Injector,
    Priority,
    seeded_rng,
)
from llm_chaos.faults.registry import (
    ENTRY_POINT_GROUP,
    FaultRegistry,
    builtin_fault_types,
    default_registry,
)

__all__ = [
    "DEFAULT_MAX_TTL",
    "ENTRY_POINT_GROUP",
    "Capability",
    "Fault",
    "FaultContext",
    "FaultHandle",
    "FaultParams",
    "FaultRegistry",
    "FaultState",
    "FaultStatus",
    "FaultTypeInfo",
    "Injector",
    "Priority",
    "builtin_fault_types",
    "default_registry",
    "seeded_rng",
]
