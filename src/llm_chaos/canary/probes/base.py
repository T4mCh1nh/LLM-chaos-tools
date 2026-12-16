"""What every probe shares: the request to the target and the result it builds."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from llm_chaos.canary.errors import ProbeRequestError
from llm_chaos.canary.golden.records import ChatMessage
from llm_chaos.canary.results import Detail, Outcome, ProbeResult
from llm_chaos.spec import ProbeKind

__all__ = ["CANARY_HEADERS", "Completion", "ProbeContext", "complete", "error_result", "verdict"]

CANARY_HEADERS = {"X-LLMChaos-Canary": "1"}
"""Sent on every canary request, so the proxy can tell canaries apart (docs/05)."""


@dataclass(frozen=True)
class ProbeContext:
    """Where and as whom a probe runs.

    Attributes:
        client: Its ``base_url`` is the target's OpenAI base URL (proxy or engine).
        model: The served model name.
        target: The target label of results and metrics.
        probe_set: The probe set label.
        timeout: Seconds before a request counts as an error.
    """

    client: httpx.AsyncClient
    model: str
    target: str
    probe_set: str
    timeout: float = 30.0


@dataclass(frozen=True)
class Completion:
    """The parts of an OpenAI completion a probe judges or records."""

    text: str
    finish_reason: str | None
    tokens: int | None
    latency_s: float


async def complete(
    ctx: ProbeContext,
    *,
    messages: Sequence[ChatMessage] | None = None,
    prompt: str | None = None,
    max_tokens: int,
) -> Completion:
    """Run one greedy (temperature 0), non-streaming completion.

    Chat messages go to ``/v1/chat/completions``, a raw prompt to ``/v1/completions``.

    Raises:
        ProbeRequestError: No response, a non-200 status, or a body that is not a completion.
    """
    body: dict[str, Any] = {
        "model": ctx.model,
        "max_tokens": max_tokens,
        "temperature": 0,
        "stream": False,
    }
    if messages is not None:
        path = "/v1/chat/completions"
        body["messages"] = [m.model_dump() for m in messages]
    else:
        path = "/v1/completions"
        body["prompt"] = prompt or ""
    started = time.perf_counter()
    try:
        response = await ctx.client.post(
            path, json=body, headers=CANARY_HEADERS, timeout=ctx.timeout
        )
    except httpx.HTTPError as exc:
        raise ProbeRequestError(f"{type(exc).__name__}: {exc}") from exc
    latency = time.perf_counter() - started
    if response.status_code != 200:
        raise ProbeRequestError(f"HTTP {response.status_code}", response.status_code)
    try:
        data = response.json()
        choice = data["choices"][0]
        text = choice["message"]["content"] if messages is not None else choice["text"]
        usage = data.get("usage") or {}
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ProbeRequestError(f"not an OpenAI completion: {exc!r}", 200) from exc
    if not isinstance(text, str):
        raise ProbeRequestError("the completion has no text", 200)
    tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
    return Completion(
        text=text,
        finish_reason=choice.get("finish_reason"),
        tokens=tokens if isinstance(tokens, int) else None,
        latency_s=latency,
    )


def verdict(
    ctx: ProbeContext,
    kind: ProbeKind,
    probe_id: str,
    completion: Completion,
    ok: bool,
    details: Mapping[str, Detail],
) -> ProbeResult:
    """The result of a probe that got an answer and judged its content."""
    return ProbeResult(
        probe_set=ctx.probe_set,
        probe_id=probe_id,
        kind=kind,
        target=ctx.target,
        outcome=Outcome.PASS if ok else Outcome.FAIL,
        ok=ok,
        score=1.0 if ok else 0.0,
        details={**details, "finishReason": completion.finish_reason},
        latency_s=completion.latency_s,
        tokens=completion.tokens,
        ts=datetime.now(UTC),
    )


def error_result(
    ctx: ProbeContext, kind: ProbeKind, probe_id: str, error: ProbeRequestError, latency_s: float
) -> ProbeResult:
    """The result of a probe that got no usable answer: outcome ``error``, not a verdict."""
    return ProbeResult(
        probe_set=ctx.probe_set,
        probe_id=probe_id,
        kind=kind,
        target=ctx.target,
        outcome=Outcome.ERROR,
        ok=False,
        score=0.0,
        details={"error": str(error), "status": error.status},
        latency_s=latency_s,
        ts=datetime.now(UTC),
    )
