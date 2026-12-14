"""What an active API fault does to a request, as a rule the gateway proxy applies.

An api.* executor does not touch traffic itself: ``inject`` adds an :class:`ApiRule` to the
proxy's rule table (``FaultContext.runtime``) and ``recover`` removes it. The proxy asks each
active rule whether it matches a request and then applies it. This keeps ``faults`` free of any
proxy import (docs/03, "Layering rules") and keeps the hot path empty when no fault is active.

Every random draw (the ``probability`` gate, latency jitter) uses the fault's seeded generator,
so the same seed and the same request order give the same affected requests.
"""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Protocol, runtime_checkable

import numpy as np

from llm_chaos.faults.api.params import (
    ApiErrorParams,
    ApiLatencyParams,
    ApiSelectorParams,
    StreamCutParams,
)

__all__ = [
    "CANARY_HEADER",
    "ApiRule",
    "ApiRuleTable",
    "ErrorRule",
    "LatencyRule",
    "RequestInfo",
    "StreamCutRule",
]

CANARY_HEADER = "x-llmchaos-canary"
"""Canary requests carry ``X-LLMChaos-Canary: 1`` (docs/05, "Scheduling and overhead")."""

_ERROR_TYPES = {
    429: "rate_limit_exceeded",
    500: "internal_server_error",
    502: "bad_gateway",
    503: "service_unavailable",
    504: "gateway_timeout",
}


@dataclass(frozen=True)
class RequestInfo:
    """What a rule may look at to decide whether a request is affected.

    Attributes:
        method: The HTTP method.
        path: The URL path, without the query string.
        headers: Request headers, with lower-case names.
        model: The ``model`` field of a JSON body, when the proxy parsed it.
    """

    method: str
    path: str
    headers: Mapping[str, str] = field(default_factory=dict)
    model: str | None = None

    @property
    def canary(self) -> bool:
        """True for canary traffic."""
        return self.headers.get(CANARY_HEADER, "").strip() == "1"


@dataclass
class ApiRule:
    """An active API fault: a selector and a seeded generator.

    Attributes:
        fault_id: The FCP fault id.
        selector: Which requests the fault affects.
        rng: The fault's generator (``FaultContext.rng``).
        hits: How many requests the rule has affected.
    """

    fault_id: str
    selector: ApiSelectorParams
    rng: np.random.Generator
    hits: int = 0

    @property
    def needs_model(self) -> bool:
        """Whether matching needs the request body's ``model`` field."""
        return self.selector.model is not None

    def matches(self, request: RequestInfo) -> bool:
        """Decide whether this request is affected, and count it if it is.

        The probability gate draws from the generator only for requests that pass every other
        filter, so unrelated traffic does not shift the seeded sequence.
        """
        sel = self.selector
        if sel.exclude_canary and request.canary:
            return False
        if sel.path is not None and not fnmatchcase(request.path, sel.path):
            return False
        if sel.model is not None and request.model != sel.model:
            return False
        for name, value in sel.header_match.items():
            if request.headers.get(name.lower()) != value:
                return False
        if sel.probability < 1.0 and self.rng.random() >= sel.probability:
            return False
        self.hits += 1
        return True

    def release(self) -> None:
        """Called when the fault is recovered. Rules that hold requests let them go."""


@dataclass
class LatencyRule(ApiRule):
    """F-API-01: sleep before forwarding, or between SSE chunks."""

    params: ApiLatencyParams = field(kw_only=True)

    @property
    def between_chunks(self) -> bool:
        """True if the delay goes between chunks rather than before the upstream call."""
        return self.params.where == "between_chunks"

    def draw_delay(self) -> float:
        """Return one delay in seconds: ``delay ± jitter``, never negative."""
        base = self.params.delay.total_seconds()
        jitter = self.params.jitter.total_seconds()
        if jitter:
            base += float(self.rng.uniform(-jitter, jitter))
        return max(0.0, base)


@dataclass
class ErrorRule(ApiRule):
    """F-API-02: answer with an error instead of calling upstream."""

    params: ApiErrorParams = field(kw_only=True)

    def response(self) -> tuple[int, list[tuple[str, str]], bytes]:
        """Return the status, headers and body of the injected error."""
        status = self.params.status
        if self.params.body is not None:
            body = self.params.body.encode()
            content_type = "text/plain; charset=utf-8"
        else:
            error = {
                "message": f"injected by llm-chaos fault {self.fault_id}",
                "type": _ERROR_TYPES[status],
                "code": status,
            }
            body = json.dumps({"error": error}).encode()
            content_type = "application/json"
        headers = [("content-type", content_type), ("content-length", str(len(body)))]
        if self.params.retry_after is not None:
            seconds = math.ceil(self.params.retry_after.total_seconds())
            headers.append(("retry-after", str(seconds)))
        return status, headers, body


@dataclass
class StreamCutRule(ApiRule):
    """F-API-03: forward ``afterChunks`` SSE events, then cut or stall the stream.

    A stalled stream is held until the fault is recovered (:meth:`release`) or the client
    goes away; then it is cut.
    """

    params: StreamCutParams = field(kw_only=True)
    released: asyncio.Event = field(default_factory=asyncio.Event)

    def release(self) -> None:
        """Let stalled streams go (they are then cut)."""
        self.released.set()


@runtime_checkable
class ApiRuleTable(Protocol):
    """The proxy's table of active rules, given to api.* executors as ``ctx.runtime``."""

    def add(self, rule: ApiRule) -> None:
        """Start applying ``rule``. Its ``fault_id`` must not be active."""
        ...

    def remove(self, fault_id: str) -> None:
        """Stop applying the rule of ``fault_id`` and release it. Idempotent."""
        ...
