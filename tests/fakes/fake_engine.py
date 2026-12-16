"""A fake OpenAI-compatible engine for proxy, canary and orchestrator tests (LC-016).

It answers like vLLM's OpenAI server (``/v1/models``, ``/v1/chat/completions``,
``/v1/completions``, streaming included) with deterministic text, so tests can compare bytes
and content. A test switches its behaviour at run time through :class:`FakeEngine` fields:

- ``healthy``: the answer is right.
- ``slow``: the answer is right, ``delay`` seconds late (and between stream chunks).
- ``error``: every generation answers ``error_status``.
- ``corrupt``: with probability ``corrupt_prob`` per request, one character of the answer is
  changed: a silent failure (HTTP 200, normal latency, wrong content). Draws come from ``seed``.

The answer to a prompt is fixed: ``Repeat exactly: X`` (or the echo probe's template,
``Repeat exactly the following string and nothing else: X``) gives ``X``, ``What is A + B?`` gives
the sum, anything else gives ``ok``.

TODO(LC-020): logprobs and prompt_logprobs, with an injectable drift, for the fingerprint probe.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.middleware.gzip import GZipMiddleware

__all__ = ["CREATED", "FakeEngine", "answer_for", "create_fake_engine"]

Mode = Literal["healthy", "slow", "error", "corrupt"]
CREATED = 1_700_000_000
"""Fixed ``created`` timestamp, so two identical requests give identical bytes."""

_REPEAT = re.compile(
    r"Repeat exactly(?: the following string and nothing else)?:\s*(.+)", re.DOTALL
)
_SUM = re.compile(r"What is (-?\d+) \+ (-?\d+)\?")
_TOKEN = re.compile(r"\S+\s*|\s+")


def answer_for(prompt: str) -> str:
    """The right answer of the fake engine to ``prompt``."""
    if match := _REPEAT.search(prompt):
        return match.group(1).strip()
    if match := _SUM.search(prompt):
        return str(int(match.group(1)) + int(match.group(2)))
    return "ok"


@dataclass
class FakeEngine:
    """Behaviour and request log of one fake engine. Change fields while it runs.

    Attributes:
        model: The served model name.
        mode: See the module docstring.
        delay: Seconds of delay in ``slow`` mode.
        error_status: Status of every generation in ``error`` mode.
        corrupt_prob: Chance per request of a corrupted answer in ``corrupt`` mode.
        seed: Seeds the corruption draws.
        requests: Every generation request received: path, headers (lower-case) and body.
    """

    model: str = "fake-model"
    mode: Mode = "healthy"
    delay: float = 0.05
    error_status: int = 500
    corrupt_prob: float = 1.0
    seed: int = 0
    requests: list[dict[str, Any]] = field(default_factory=list)
    rng: np.random.Generator = field(init=False)

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(self.seed)

    def text(self, prompt: str) -> str:
        """The answer this engine gives now: right, or corrupted in ``corrupt`` mode."""
        answer = answer_for(prompt)
        if self.mode != "corrupt" or self.rng.random() >= self.corrupt_prob:
            return answer
        i = int(self.rng.integers(len(answer)))
        swapped = "#" if answer[i] != "#" else "%"
        return answer[:i] + swapped + answer[i + 1 :]


def _request_id(prefix: str, body: bytes) -> str:
    return f"{prefix}-{hashlib.sha256(body).hexdigest()[:16]}"


def _prompt_of(chat: bool, body: dict[str, Any]) -> str:
    if chat:
        messages = body.get("messages") or []
        users = [m.get("content", "") for m in messages if m.get("role") == "user"]
        return str(users[-1]) if users else ""
    prompt = body.get("prompt", "")
    return prompt if isinstance(prompt, str) else str(prompt[0] if prompt else "")


def _sse(data: dict[str, Any] | str) -> bytes:
    payload = data if isinstance(data, str) else json.dumps(data, separators=(",", ":"))
    return f"data: {payload}\n\n".encode()


def create_fake_engine(engine: FakeEngine | None = None, *, gzip: bool = False) -> FastAPI:
    """Build the app. ``app.state.engine`` is the :class:`FakeEngine` to steer.

    Args:
        engine: Behaviour; a healthy engine by default.
        gzip: Compress responses (all sizes), to test that the proxy passes encodings through.
    """
    state = FakeEngine() if engine is None else engine
    app = FastAPI(title="fake engine")
    app.state.engine = state
    if gzip:
        app.add_middleware(GZipMiddleware, minimum_size=0)

    @app.get("/health")
    async def health() -> Response:
        return Response(status_code=200)

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        card = {"id": state.model, "object": "model", "created": CREATED, "owned_by": "llm-chaos"}
        return {"object": "list", "data": [card]}

    async def generate(request: Request, chat: bool) -> Response:
        raw = await request.body()
        body = json.loads(raw)
        state.requests.append(
            {
                "path": request.url.path,
                "headers": {k.lower(): v for k, v in request.headers.items()},
                "body": body,
            }
        )
        if state.mode == "error":
            error = {"message": "fake engine error", "type": "internal_error"}
            return JSONResponse(
                {"error": {**error, "code": state.error_status}}, state.error_status
            )
        if state.mode == "slow":
            await asyncio.sleep(state.delay)
        tokens = _TOKEN.findall(state.text(_prompt_of(chat, body)))
        limit = body.get("max_tokens")
        finish = "stop"
        if isinstance(limit, int) and len(tokens) > limit:
            tokens, finish = tokens[:limit], "length"
        prompt_tokens = len(_prompt_of(chat, body).split())
        usage = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": len(tokens),
            "total_tokens": prompt_tokens + len(tokens),
        }
        rid = _request_id("chatcmpl" if chat else "cmpl", raw)
        if body.get("stream"):
            include_usage = bool((body.get("stream_options") or {}).get("include_usage"))
            stream = _stream(state, chat, rid, tokens, finish, usage if include_usage else None)
            return StreamingResponse(stream, media_type="text/event-stream")
        text = "".join(tokens)
        if chat:
            choice: dict[str, Any] = {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "logprobs": None,
                "finish_reason": finish,
            }
            obj = "chat.completion"
        else:
            choice = {"index": 0, "text": text, "logprobs": None, "finish_reason": finish}
            obj = "text_completion"
        return JSONResponse(
            {
                "id": rid,
                "object": obj,
                "created": CREATED,
                "model": state.model,
                "choices": [choice],
                "usage": usage,
            }
        )

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> Response:
        return await generate(request, chat=True)

    @app.post("/v1/completions")
    async def completions(request: Request) -> Response:
        return await generate(request, chat=False)

    return app


async def _stream(
    state: FakeEngine,
    chat: bool,
    rid: str,
    tokens: list[str],
    finish: str,
    usage: dict[str, int] | None,
) -> AsyncIterator[bytes]:
    obj = "chat.completion.chunk" if chat else "text_completion"

    def chunk(choice: dict[str, Any] | None, extra: dict[str, Any] | None = None) -> bytes:
        data: dict[str, Any] = {
            "id": rid,
            "object": obj,
            "created": CREATED,
            "model": state.model,
            "choices": [] if choice is None else [choice],
        }
        return _sse({**data, **(extra or {})})

    def piece(text: str, reason: str | None) -> dict[str, Any]:
        if chat:
            return {
                "index": 0,
                "delta": {"content": text},
                "logprobs": None,
                "finish_reason": reason,
            }
        return {"index": 0, "text": text, "logprobs": None, "finish_reason": reason}

    if chat:
        role = {"role": "assistant", "content": ""}
        yield chunk({"index": 0, "delta": role, "logprobs": None, "finish_reason": None})
    for token in tokens:
        if state.mode == "slow":
            await asyncio.sleep(state.delay)
        yield chunk(piece(token, None))
    yield chunk(piece("", finish))
    if usage is not None:
        yield chunk(None, {"usage": usage})
    yield _sse("[DONE]")
