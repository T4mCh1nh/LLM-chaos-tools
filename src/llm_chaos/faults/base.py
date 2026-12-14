"""The fault model that every injector builds on: type metadata, params, context and lifecycle.

A fault type is described by a :class:`FaultTypeInfo` (pure metadata plus its params model)
and executed by a :class:`Fault` subclass that lives inside an injector process. The control
plane only needs the metadata and the params; it never imports an executor.

The contract is ``README.md`` in this folder and docs/04-fault-catalog.md.
"""

from __future__ import annotations

import re
import zlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, ClassVar, Generic, TypeVar

import numpy as np
from pydantic import BaseModel, ConfigDict, JsonValue
from pydantic.alias_generators import to_camel

__all__ = [
    "DEFAULT_MAX_TTL",
    "Capability",
    "Fault",
    "FaultContext",
    "FaultHandle",
    "FaultParams",
    "FaultState",
    "FaultStatus",
    "FaultTypeInfo",
    "Injector",
    "Priority",
    "seeded_rng",
]

DEFAULT_MAX_TTL = timedelta(minutes=30)
"""The lease cap of a fault type that does not set its own ``max_ttl``."""

_TYPE_NAME_RE = re.compile(r"[a-z][a-z0-9]*\.[a-z][a-z0-9_]*")
_EXECUTOR_RE = re.compile(r"[A-Za-z_][\w.]*:[A-Za-z_]\w*")


class Injector(StrEnum):
    """The process that executes a fault type: the ``injector`` field of a fault step."""

    PROXY = "proxy"
    NODE = "node"
    ENGINE = "engine"
    K8S = "k8s"


class Capability(StrEnum):
    """What an injector or its host must provide for a fault type to run."""

    GPU = "gpu"
    ROOT = "root"
    NET_ADMIN = "net_admin"
    HOST_PID = "host_pid"
    EAGER = "eager"  # vLLM started with --enforce-eager (hooks inside the forward pass)
    TENSOR_PARALLEL = "tensor_parallel"  # TP >= 2
    DEV_MODE = "dev_mode"  # VLLM_SERVER_DEV_MODE=1, for /reset_prefix_cache
    K8S_API = "k8s_api"


class Priority(StrEnum):
    """MoSCoW priority of a fault type in the catalog."""

    MUST = "must"
    SHOULD = "should"
    COULD = "could"


class FaultState(StrEnum):
    """The states of the fault lifecycle (docs/03-architecture.md, "Fault lifecycle")."""

    REQUESTED = "requested"
    REJECTED = "rejected"
    INJECTING = "injecting"
    ACTIVE = "active"
    FAILED = "failed"
    RECOVERING = "recovering"
    RECOVERED = "recovered"


class FaultParams(BaseModel):
    """Base class of every fault's params model.

    Params are frozen, reject unknown fields (no silent typos), and use camelCase in YAML and
    JSON (``elementsPerBlock``) while Python code uses snake_case (``elements_per_block``).
    """

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        alias_generator=to_camel,
        populate_by_name=True,
    )


@dataclass(frozen=True)
class FaultTypeInfo:
    """Everything the control plane knows about a fault type, without importing its executor.

    Attributes:
        type_name: ``layer.snake_name``, the ``type`` of a fault step.
        catalog_id: The ``F-<LAYER>-nn`` id from docs/04-fault-catalog.md.
        params_model: The pure Pydantic model of the params.
        injector: The injector that executes it.
        summary: One line for ``llmchaos faults list``.
        priority: The MoSCoW priority.
        requires: Capabilities the injector must report.
        reversible: True if ``recover()`` restores the exact prior state.
        max_ttl: The cap on the lease length.
        executor: ``"module:Class"`` of the :class:`Fault` subclass, imported only by the
            injector. None while the type is only specified (its card is not done).
        card: The backlog card that implements it.
    """

    type_name: str
    catalog_id: str
    params_model: type[FaultParams]
    injector: Injector
    summary: str
    priority: Priority = Priority.MUST
    requires: frozenset[Capability] = frozenset()
    reversible: bool = True
    max_ttl: timedelta = DEFAULT_MAX_TTL
    executor: str | None = None
    card: str | None = None

    def __post_init__(self) -> None:
        if not _TYPE_NAME_RE.fullmatch(self.type_name):
            raise ValueError(f"fault type {self.type_name!r} is not 'layer.snake_name'")
        if not (isinstance(self.params_model, type) and issubclass(self.params_model, FaultParams)):
            raise TypeError(f"{self.type_name}: params_model must subclass FaultParams")
        if self.max_ttl <= timedelta(0):
            raise ValueError(f"{self.type_name}: max_ttl must be positive")
        if self.executor is not None and not _EXECUTOR_RE.fullmatch(self.executor):
            raise ValueError(f"{self.type_name}: executor must be 'module:Class'")

    @property
    def layer(self) -> str:
        """The layer prefix of the type name: ``model`` for ``model.kv_bitflip``."""
        return self.type_name.split(".", 1)[0]


def seeded_rng(seed: int, fault_id: str) -> np.random.Generator:
    """Return the generator a fault uses for every random choice.

    It mixes the experiment seed with the fault id, so two faults of one experiment draw
    different numbers while a rerun with the same seed draws the same ones.
    """
    return np.random.default_rng([seed & 0xFFFFFFFFFFFFFFFF, zlib.crc32(fault_id.encode())])


@dataclass
class FaultContext:
    """What an executor gets from its injector when a fault is created.

    Attributes:
        fault_id: The FCP fault id.
        seed: The seed from the inject request, recorded for replay.
        rng: The generator for every random choice (``seeded_rng(seed, fault_id)``).
        experiment: The experiment name, if any.
        runtime: Injector-specific access to the target, for example the vLLM worker in the
            engine plugin. The control plane never sets it.
    """

    fault_id: str
    seed: int
    rng: np.random.Generator
    experiment: str | None = None
    runtime: Any = None


@dataclass
class FaultHandle:
    """The record of one injection, shared by ``inject``, ``recover`` and ``status``.

    The injector creates the handle **before** calling ``inject``, and the executor records its
    undo information in it before each change. So ``recover`` can undo a partial injection
    after ``inject`` raised.

    Attributes:
        fault_id: The FCP fault id.
        type_name: The fault type.
        created_at: When the injector created the handle.
        undo: Executor-private undo log (for example original bits). None means nothing to undo.
        details: What the injection did, for ``FaultRecord.details`` and replay (JSON values).
        recovered: Set by the executor once the fault has been undone.
    """

    fault_id: str
    type_name: str
    created_at: datetime
    undo: Any = None
    details: dict[str, JsonValue] = field(default_factory=dict)
    recovered: bool = False


class FaultStatus(BaseModel):
    """The state of one fault as its executor reports it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    state: FaultState
    details: dict[str, JsonValue] = {}


P = TypeVar("P", bound=FaultParams)


class Fault(ABC, Generic[P]):
    """Base class of every fault executor. It runs inside an injector process.

    Subclasses set ``info`` and implement ``inject`` and ``recover``. Rules (README.md):
    ``recover`` is idempotent and works after a failed or partial ``inject``; a reversible fault
    restores the exact original state from its undo log; every random choice uses
    ``ctx.rng``; with no active fault the executor adds no work to the hot path.

    Args:
        params: The validated params.
        ctx: The context the injector built for this fault.
    """

    info: ClassVar[FaultTypeInfo]

    def __init__(self, params: P, ctx: FaultContext) -> None:
        self.params = params
        self.ctx = ctx

    def validate(self) -> None:
        """Cheap pre-checks against the live target, before anything changes.

        Raises:
            FaultRejectedError: If the fault cannot run here (nothing has been changed).
        """

    @abstractmethod
    def inject(self, handle: FaultHandle) -> None:
        """Apply the fault. Record undo information in ``handle.undo`` before each change.

        Raises:
            InjectionFailedError: If applying failed. The injector then calls ``recover``.
        """

    @abstractmethod
    def recover(self, handle: FaultHandle) -> None:
        """Undo the fault and set ``handle.recovered``. Idempotent; works on a partial handle."""

    def status(self, handle: FaultHandle) -> FaultStatus:
        """Report the fault's state. The default derives it from the handle."""
        state = FaultState.RECOVERED if handle.recovered else FaultState.ACTIVE
        return FaultStatus(state=state, details=dict(handle.details))
