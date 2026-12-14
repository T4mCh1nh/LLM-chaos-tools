"""A fake engine and the proxy on real localhost sockets; the admin API in-process."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest

from fakes.fake_engine import FakeEngine, create_fake_engine
from fakes.servers import serve_app
from llm_chaos.control import FaultRecord, FcpClient, InjectRequest
from llm_chaos.proxy import Proxy, ProxyConfig, build_proxy
from llm_chaos.safety import AuditLog, LabGuard

TOKEN = "test-token"
LAB_ENV = {"LLMCHAOS_LAB_MODE": "1", "LLMCHAOS_ALLOWED_TARGETS": "127.0.0.1"}
CHAT = "/v1/chat/completions"


@dataclass
class Stack:
    """The pieces of one test: engine behaviour, URLs, the proxy and its admin client."""

    engine: FakeEngine
    engine_url: str
    proxy_url: str
    proxy: Proxy
    fcp: FcpClient
    http: httpx.AsyncClient
    delays: list[float] = field(default_factory=list)

    async def inject(
        self, type_name: str, fault_id: str = "t/f/1", seed: int = 7, **params: Any
    ) -> FaultRecord:
        body = {"id": fault_id, "type": type_name, "params": params, "ttl": "60s", "seed": seed}
        return await self.fcp.inject(InjectRequest.model_validate(body))

    async def chat(
        self, text: str = "Repeat exactly: one two three", *, base: str | None = None, **kw: Any
    ) -> httpx.Response:
        return await self.http.post(f"{base or self.proxy_url}{CHAT}", **chat_args(text, **kw))


def chat_args(
    text: str, *, stream: bool = False, canary: bool = False, model: str = "fake-model"
) -> dict[str, Any]:
    """Keyword arguments of an httpx request for one chat completion."""
    body = {"model": model, "messages": [{"role": "user", "content": text}], "stream": stream}
    headers = {"X-LLMChaos-Canary": "1"} if canary else {}
    return {"json": body, "headers": headers}


async def _record_sleep(delays: list[float], seconds: float) -> None:
    delays.append(seconds)
    await asyncio.sleep(0)


@pytest.fixture
async def make_stack(tmp_path: Path) -> AsyncIterator[Callable[..., Any]]:
    """Build stacks; ``gzip`` compresses the engine's responses, ``env`` replaces LAB_ENV."""
    async with AsyncExitStack() as exits:

        async def make(*, gzip: bool = False, env: dict[str, str] | None = None) -> Stack:
            engine = FakeEngine()
            engine_url = await exits.enter_async_context(
                serve_app(create_fake_engine(engine, gzip=gzip))
            )
            delays: list[float] = []
            proxy = build_proxy(
                ProxyConfig(upstream=engine_url, token=TOKEN),
                guard=LabGuard(LAB_ENV if env is None else env),
                audit=AuditLog(tmp_path / "audit.jsonl", fsync=False),
                sleep=lambda s: _record_sleep(delays, s),
            )
            proxy_url = await exits.enter_async_context(serve_app(proxy.data))
            fcp = await exits.enter_async_context(
                FcpClient(
                    "http://admin.test",
                    TOKEN,
                    retries=0,
                    transport=httpx.ASGITransport(app=proxy.admin),
                )
            )
            http = await exits.enter_async_context(httpx.AsyncClient(timeout=10, trust_env=False))
            return Stack(engine, engine_url, proxy_url, proxy, fcp, http, delays)

        yield make


@pytest.fixture
async def stack(make_stack: Callable[..., Any]) -> Stack:
    result: Stack = await make_stack()
    return result
