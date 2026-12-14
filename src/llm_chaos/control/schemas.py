"""FCP v0 payloads (docs/03-architecture.md, "Fault Control Protocol (FCP) v0").

Requests reject unknown fields. Responses ignore them, so an older client keeps working when
an injector adds a field.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
)
from pydantic.alias_generators import to_camel

from llm_chaos.durations import Duration
from llm_chaos.faults.base import FaultState

__all__ = [
    "PROBLEM_CONTENT_TYPE",
    "Capabilities",
    "FaultId",
    "FaultRecord",
    "Health",
    "InjectRequest",
    "LeaseRenewal",
    "PanicResult",
    "Problem",
]

PROBLEM_CONTENT_TYPE = "application/problem+json"


def _routable(value: str) -> str:
    # "/lease" is the heartbeat route under /v1/faults/{id}; an id ending in it is ambiguous.
    if value.endswith("/lease"):
        raise ValueError("a fault id must not end with '/lease'")
    return value


FaultId = Annotated[
    str,
    StringConstraints(max_length=253, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"),
    AfterValidator(_routable),
]
"""A client-chosen fault id, such as ``kv-bitflip-silent/flip-kv/1``."""


def _positive(value: timedelta) -> timedelta:
    if value <= timedelta(0):
        raise ValueError("ttl must be positive")
    return value


Ttl = Annotated[Duration, AfterValidator(_positive)]


class _Request(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, alias_generator=to_camel, populate_by_name=True
    )


class _Response(BaseModel):
    model_config = ConfigDict(
        extra="ignore", frozen=True, alias_generator=to_camel, populate_by_name=True
    )


class InjectRequest(_Request):
    """``POST /v1/faults``. Idempotent on ``id``: a retry never injects twice."""

    id: FaultId
    type: str = Field(min_length=1)
    params: dict[str, JsonValue] = Field(default_factory=dict)
    ttl: Ttl
    seed: int
    experiment: str | None = None


class LeaseRenewal(_Request):
    """``POST /v1/faults/{id}/lease``: the heartbeat. Without ``ttl`` the lease keeps its length."""

    ttl: Ttl | None = None


class FaultRecord(_Response):
    """What an injector knows about one fault.

    Attributes:
        injected_at: When the fault became active (None if it never did).
        lease_expires_at: When the injector recovers it unless the lease is renewed.
        recovered_at: When recovery finished.
        recovery_reason: ``delete``, ``ttl`` or ``panic``.
        details: What the executor did (blocks hit, flips, ...), for the run record.
        error: The last error, for state ``failed``.
    """

    id: str
    type: str
    state: FaultState
    injected_at: AwareDatetime | None = None
    lease_expires_at: AwareDatetime | None = None
    recovered_at: AwareDatetime | None = None
    recovery_reason: str | None = None
    details: dict[str, JsonValue] = Field(default_factory=dict)
    error: str | None = None


class Health(_Response):
    """``GET /v1/healthz``: liveness and the injector's identity."""

    status: Literal["ok"] = "ok"
    injector: str
    version: str
    rank: int | None = None


class Capabilities(_Response):
    """``GET /v1/capabilities``: the fault types this injector executes, and its features."""

    fault_types: list[str]
    features: dict[str, bool] = Field(default_factory=dict)


class PanicResult(_Response):
    """``POST /v1/panic``: the faults recovered, and those whose recovery failed (retried)."""

    recovered: list[str] = Field(default_factory=list)
    failed: list[str] = Field(default_factory=list)


class Problem(_Response):
    """An RFC 7807 error body (``application/problem+json``)."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    instance: str | None = None
