"""Params of the API-layer faults (api.*), executed by the gateway proxy. Pure Pydantic.

The fields follow docs/04-fault-catalog.md, cards F-API-01..04.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from pydantic import Field, JsonValue, model_validator

from llm_chaos.durations import Duration
from llm_chaos.faults.base import FaultParams, FaultTypeInfo, Injector, Priority
from llm_chaos.faults.common import Probability

__all__ = [
    "ERROR_INFO",
    "FAULT_TYPES",
    "LATENCY_INFO",
    "REQUEST_MUTATION_INFO",
    "STREAM_CUT_INFO",
    "ApiErrorParams",
    "ApiLatencyParams",
    "ApiSelectorParams",
    "RequestMutationParams",
    "StreamCutParams",
]


class ApiSelectorParams(FaultParams):
    """Which requests an API fault affects. Shared by every api.* fault.

    Attributes:
        probability: Chance that a matching request is affected.
        path: Only requests whose path matches this glob (``/v1/chat/*``), or all.
        model: Only requests for this model name, or all.
        header_match: Only requests carrying all of these header values.
        exclude_canary: Leave requests with ``X-LLMChaos-Canary: 1`` alone.
    """

    probability: Probability = 1.0
    path: str | None = None
    model: str | None = None
    header_match: dict[str, str] = Field(default_factory=dict)
    exclude_canary: bool = False


class ApiLatencyParams(ApiSelectorParams):
    """F-API-01: sleep ``delay ± jitter`` before forwarding, or between SSE chunks."""

    delay: Duration
    jitter: Duration = timedelta(0)
    where: Literal["before_upstream", "between_chunks"] = "before_upstream"


class ApiErrorParams(ApiSelectorParams):
    """F-API-02: answer ``status`` without calling upstream."""

    status: Literal[429, 500, 502, 503, 504] = 503
    body: str | None = None
    retry_after: Duration | None = None


class StreamCutParams(ApiSelectorParams):
    """F-API-03: forward ``afterChunks`` SSE chunks, then cut or stall the stream."""

    after_chunks: int = Field(default=1, ge=0)
    mode: Literal["cut", "stall"] = "cut"


class RequestMutationParams(ApiSelectorParams):
    """F-API-04: rewrite requests like a misconfigured gateway would.

    Attributes:
        set_: Request fields to override (``temperature``, ``model``, ``max_tokens``, …).
            Written ``set`` in YAML.
        drop_system_prompt: Remove the system message.
        truncate_system_prompt: Keep only this many characters of the system message.
    """

    set_: dict[str, JsonValue] = Field(default_factory=dict, alias="set")
    drop_system_prompt: bool = False
    truncate_system_prompt: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _one_mutation(self) -> RequestMutationParams:
        if not (self.set_ or self.drop_system_prompt or self.truncate_system_prompt is not None):
            raise ValueError("set at least one of set, dropSystemPrompt, truncateSystemPrompt")
        if self.drop_system_prompt and self.truncate_system_prompt is not None:
            raise ValueError("dropSystemPrompt and truncateSystemPrompt are exclusive")
        return self


LATENCY_INFO = FaultTypeInfo(
    type_name="api.latency",
    catalog_id="F-API-01",
    params_model=ApiLatencyParams,
    injector=Injector.PROXY,
    summary="Delay requests or SSE chunks at the gateway.",
    executor="llm_chaos.faults.api.executors:ApiLatency",
    card="LC-016",
)

ERROR_INFO = FaultTypeInfo(
    type_name="api.error",
    catalog_id="F-API-02",
    params_model=ApiErrorParams,
    injector=Injector.PROXY,
    summary="Answer with 5xx or 429 without calling upstream.",
    executor="llm_chaos.faults.api.executors:ApiError",
    card="LC-016",
)

STREAM_CUT_INFO = FaultTypeInfo(
    type_name="api.stream_cut",
    catalog_id="F-API-03",
    params_model=StreamCutParams,
    injector=Injector.PROXY,
    summary="Cut or stall an SSE stream after N chunks.",
    priority=Priority.SHOULD,
    executor="llm_chaos.faults.api.executors:ApiStreamCut",
    card="LC-016",
)

REQUEST_MUTATION_INFO = FaultTypeInfo(
    type_name="api.request_mutation",
    catalog_id="F-API-04",
    params_model=RequestMutationParams,
    injector=Injector.PROXY,
    summary="Rewrite requests: sampling params, system prompt, model name.",
    priority=Priority.SHOULD,
    card="LC-036",
)

FAULT_TYPES = (LATENCY_INFO, ERROR_INFO, STREAM_CUT_INFO, REQUEST_MUTATION_INFO)
