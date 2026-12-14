"""The proxy's data path: a transparent reverse proxy that applies the active API rules.

It is a plain ASGI app rather than a FastAPI one: there is nothing to validate or route, and
every layer it skips is latency it does not add (NFR-03). With no active rule it reads the
request, forwards it and copies the response bytes as they arrive (``aiter_raw``), so SSE
streams and compressed bodies pass through byte for byte.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from llm_chaos.faults.api.rules import (
    CANARY_HEADER,
    ApiRule,
    ErrorRule,
    LatencyRule,
    RequestInfo,
    StreamCutRule,
)
from llm_chaos.observability.metrics import ProxyMetrics
from llm_chaos.proxy.sse import SseSplitter
from llm_chaos.proxy.table import RuleTable

__all__ = ["ROUTES", "ProxyApp", "default_upstream_client"]

log = logging.getLogger(__name__)

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
Sleep = Callable[[float], Awaitable[None]]

ROUTES = frozenset({"/v1/chat/completions", "/v1/completions", "/v1/models"})
"""Routes named in the metrics; any other path is counted as ``other`` to bound cardinality."""

# RFC 9110 §7.6.1: connection-specific headers are not forwarded. Host and content-length are
# set again by httpx for the upstream request.
_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
_NOT_FORWARDED_UP = _HOP_BY_HOP | {"host", "content-length"}


def default_upstream_client() -> httpx.AsyncClient:
    """The client used to reach the engine.

    No read timeout: a generation, or a stream an engine fault slows down, may take long, and
    the proxy must not add failures of its own. Redirects are passed to the client as they are.
    """
    return httpx.AsyncClient(
        timeout=httpx.Timeout(connect=5.0, read=None, write=30.0, pool=None),
        limits=httpx.Limits(max_connections=1000, max_keepalive_connections=100),
        follow_redirects=False,
        trust_env=False,
    )


@dataclass
class _Plan:
    """What the matched rules do to one request."""

    error: ErrorRule | None = None
    delay_before: float = 0.0
    between: list[LatencyRule] = field(default_factory=list)
    cut: StreamCutRule | None = None

    @property
    def touches_stream(self) -> bool:
        return bool(self.between) or self.cut is not None


def _plan(rules: tuple[ApiRule, ...], request: RequestInfo) -> _Plan:
    plan = _Plan()
    for rule in rules:
        if not rule.matches(request):
            continue
        if isinstance(rule, ErrorRule):
            plan.error = plan.error or rule
        elif isinstance(rule, LatencyRule):
            if rule.between_chunks:
                plan.between.append(rule)
            else:
                plan.delay_before += rule.draw_delay()
        elif isinstance(rule, StreamCutRule):
            plan.cut = plan.cut or rule
    return plan


def _model_of(body: bytes) -> str | None:
    try:
        data = json.loads(body)
    except ValueError:
        return None
    model = data.get("model") if isinstance(data, dict) else None
    return model if isinstance(model, str) else None


def _error_body(status: int, message: str, kind: str) -> bytes:
    return json.dumps({"error": {"message": message, "type": kind, "code": status}}).encode()


class ProxyApp:
    """ASGI app of the data path.

    Args:
        upstream: Base URL of the engine's OpenAI server, e.g. ``http://localhost:8000``.
        rules: The rule table the api.* executors fill.
        metrics: Where to count requests.
        client: The upstream client. Built on startup (ASGI lifespan) if not given; a client
            passed in is not closed by the app.
        sleep: Injected for tests.
    """

    def __init__(
        self,
        upstream: str,
        rules: RuleTable,
        metrics: ProxyMetrics,
        *,
        client: httpx.AsyncClient | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.upstream = upstream.rstrip("/")
        self.rules = rules
        self.metrics = metrics
        self._client = client
        self._owns_client = client is None
        self._sleep = sleep

    @property
    def client(self) -> httpx.AsyncClient:
        """The upstream client, created on first use if the lifespan did not run."""
        if self._client is None:
            self._client = default_upstream_client()
        return self._client

    async def aclose(self) -> None:
        """Close the upstream client if the app created it."""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._lifespan(receive, send)
        elif scope["type"] == "http":
            await self._http(scope, receive, send)
        else:  # websockets: the OpenAI API has none
            raise RuntimeError(f"unsupported ASGI scope {scope['type']!r}")

    async def _lifespan(self, receive: Receive, send: Send) -> None:
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                _ = self.client
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await self.aclose()
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def _http(self, scope: Scope, receive: Receive, send: Send) -> None:
        started = time.perf_counter()
        path: str = scope["path"]
        headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in scope["headers"]]
        canary = any(k.lower() == CANARY_HEADER and v.strip() == "1" for k, v in headers)
        body = await _read_body(receive)
        status = 0
        try:
            status = await self._forward(scope, receive, send, path, headers, body)
        finally:
            route = path if path in ROUTES else "other"
            self.metrics.observe(route, status, canary, time.perf_counter() - started)

    async def _forward(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        path: str,
        headers: list[tuple[str, str]],
        body: bytes,
    ) -> int:
        plan = _Plan()
        rules = self.rules.rules
        if rules:  # the fast path skips all of this
            info = RequestInfo(
                method=scope["method"],
                path=path,
                headers={k.lower(): v for k, v in headers},
                model=_model_of(body) if self.rules.needs_model else None,
            )
            plan = _plan(rules, info)
            if plan.error is not None:
                status, out_headers, payload = plan.error.response()
                await _respond(send, status, out_headers, payload)
                return status
            if plan.delay_before:
                await self._sleep(plan.delay_before)

        up_headers = [(k, v) for k, v in headers if k.lower() not in _NOT_FORWARDED_UP]
        if plan.touches_stream:
            # Events are counted in the bytes on the wire, so the stream must not be compressed.
            up_headers = [(k, v) for k, v in up_headers if k.lower() != "accept-encoding"]
            up_headers.append(("accept-encoding", "identity"))
        # raw_path keeps the client's percent-encoding. Some servers put the query in it too.
        raw_path: bytes = scope.get("raw_path") or path.encode()
        url = self.upstream + raw_path.split(b"?", 1)[0].decode("latin-1")
        if scope.get("query_string"):
            url += "?" + scope["query_string"].decode("latin-1")
        request = self.client.build_request(scope["method"], url, headers=up_headers, content=body)
        try:
            response = await self.client.send(request, stream=True)
        except httpx.TimeoutException as exc:
            return await _upstream_error(send, 504, "gateway_timeout", exc)
        except httpx.TransportError as exc:
            return await _upstream_error(send, 502, "bad_gateway", exc)

        try:
            await send(
                {
                    "type": "http.response.start",
                    "status": response.status_code,
                    "headers": [
                        (k.encode("latin-1"), v.encode("latin-1"))
                        for k, v in response.headers.multi_items()
                        if k.lower() not in _HOP_BY_HOP
                    ],
                }
            )
            is_sse = response.headers.get("content-type", "").startswith("text/event-stream")
            if is_sse and plan.touches_stream:
                await self._faulty_stream(response, receive, send, plan)
            else:
                async for chunk in response.aiter_raw():
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
                await send({"type": "http.response.body", "body": b"", "more_body": False})
        except httpx.TransportError as exc:
            # The engine went away mid-response. The status is already sent, so all that is
            # left is to end the response unfinished, as the engine did.
            log.warning("upstream failed mid-response", extra={"url": url, "error": str(exc)})
        finally:
            await response.aclose()
        return response.status_code

    async def _faulty_stream(
        self, response: httpx.Response, receive: Receive, send: Send, plan: _Plan
    ) -> None:
        splitter = SseSplitter()
        sent = 0
        cut = plan.cut
        async for chunk in response.aiter_raw():
            for event in splitter.feed(chunk):
                if cut is not None and sent >= cut.params.after_chunks:
                    await self._end_cut(cut, receive)
                    return
                if sent and plan.between:
                    await self._sleep(sum(rule.draw_delay() for rule in plan.between))
                await send({"type": "http.response.body", "body": event, "more_body": True})
                sent += 1
        rest = splitter.flush()
        await send({"type": "http.response.body", "body": rest, "more_body": False})

    async def _end_cut(self, rule: StreamCutRule, receive: Receive) -> None:
        """Leave the response unfinished; for ``stall``, first hold it open."""
        if rule.params.mode == "stall":
            disconnect = asyncio.ensure_future(_wait_disconnect(receive))
            release = asyncio.ensure_future(rule.released.wait())
            try:
                await asyncio.wait({disconnect, release}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in (disconnect, release):
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
        # Returning without the final body message makes the server drop the connection:
        # the client sees a truncated stream, which is the fault.
        log.info("stream cut", extra={"fault_id": rule.fault_id, "mode": rule.params.mode})


async def _read_body(receive: Receive) -> bytes:
    parts: list[bytes] = []
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            break
        parts.append(message.get("body", b""))
        if not message.get("more_body", False):
            break
    return b"".join(parts)


async def _wait_disconnect(receive: Receive) -> None:
    while (await receive())["type"] != "http.disconnect":
        pass


async def _respond(send: Send, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(k.encode("latin-1"), v.encode("latin-1")) for k, v in headers],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


async def _upstream_error(send: Send, status: int, kind: str, exc: Exception) -> int:
    log.warning("upstream unreachable", extra={"error": str(exc)})
    body = _error_body(status, f"llm-chaos proxy: upstream failed: {exc}", kind)
    headers = [("content-type", "application/json"), ("content-length", str(len(body)))]
    await _respond(send, status, headers, body)
    return status
