"""Gateway proxy (LC-016): passthrough, the three API faults, canary handling, metrics."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from llm_chaos.errors import FcpError
from llm_chaos.faults.base import FaultState, seeded_rng
from llm_chaos.proxy import ProxyConfig, proxy_executors

from .conftest import CHAT, LAB_ENV, Stack, chat_args


async def _raw(http: httpx.AsyncClient, method: str, url: str, **kw: Any) -> tuple[int, bytes]:
    """Status and the bytes on the wire (not decoded)."""
    async with http.stream(method, url, **kw) as response:
        body = b"".join([chunk async for chunk in response.aiter_raw()])
    return response.status_code, body


async def _read_stream(
    http: httpx.AsyncClient,
    url: str,
    got: bytearray,
    first: asyncio.Event | None = None,
    **kw: Any,
) -> None:
    async with http.stream("POST", url, **kw) as response:
        assert response.status_code == 200
        async for chunk in response.aiter_raw():
            got += chunk
            if first is not None:
                first.set()


async def _events_until_cut(
    http: httpx.AsyncClient, url: str, first: asyncio.Event | None = None, **kw: Any
) -> bytes:
    """Read a stream that the proxy cuts; return what arrived before the cut."""
    got = bytearray()
    with pytest.raises(httpx.RemoteProtocolError):
        await _read_stream(http, url, got, first, **kw)
    return bytes(got)


def _events(body: bytes) -> list[bytes]:
    return [event + b"\n\n" for event in body.split(b"\n\n") if event]


# --- passthrough


async def test_sse_stream_is_byte_exact(stack: Stack) -> None:
    kw = chat_args("Repeat exactly: the quick brown fox", stream=True)
    direct = await _raw(stack.http, "POST", stack.engine_url + CHAT, **kw)
    proxied = await _raw(stack.http, "POST", stack.proxy_url + CHAT, **kw)
    assert proxied == direct
    assert direct[1].endswith(b"data: [DONE]\n\n")
    assert len(_events(direct[1])) == 7  # role, 4 tokens, finish, [DONE]


@pytest.mark.parametrize("path", ["/v1/models", "/v1/completions"])
async def test_json_responses_are_byte_exact(stack: Stack, path: str) -> None:
    method = "GET" if path == "/v1/models" else "POST"
    kw = {} if method == "GET" else {"json": {"model": "fake-model", "prompt": "What is 2 + 3?"}}
    assert await _raw(stack.http, method, stack.proxy_url + path, **kw) == await _raw(
        stack.http, method, stack.engine_url + path, **kw
    )


async def test_compressed_bodies_pass_through(make_stack: Callable[..., Any]) -> None:
    stack: Stack = await make_stack(gzip=True)
    headers = {"Accept-Encoding": "gzip"}
    async with stack.http.stream("GET", stack.proxy_url + "/v1/models", headers=headers) as r:
        raw = b"".join([chunk async for chunk in r.aiter_raw()])
    assert r.headers["content-encoding"] == "gzip"
    assert (
        raw == (await _raw(stack.http, "GET", stack.engine_url + "/v1/models", headers=headers))[1]
    )
    assert raw[:2] == b"\x1f\x8b"


async def test_headers_and_query_are_forwarded(stack: Stack) -> None:
    response = await stack.http.post(
        f"{stack.proxy_url}/v1/completions?trace=1",
        json={"model": "fake-model", "prompt": "Repeat exactly: hi"},
        headers={"X-LLMChaos-Canary": "1", "Authorization": "Bearer user-key"},
    )
    assert response.json()["choices"][0]["text"] == "hi"
    seen = stack.engine.requests[-1]["headers"]
    assert seen["x-llmchaos-canary"] == "1"
    assert seen["authorization"] == "Bearer user-key"
    assert seen["host"] != stack.proxy_url.removeprefix("http://")


async def test_engine_errors_pass_through(stack: Stack) -> None:
    stack.engine.mode = "error"
    direct = await _raw(stack.http, "POST", stack.engine_url + CHAT, **chat_args("x"))
    proxied = await _raw(stack.http, "POST", stack.proxy_url + CHAT, **chat_args("x"))
    assert proxied == direct
    assert direct[0] == 500


async def test_unreachable_engine_is_502(stack: Stack) -> None:
    stack.proxy.data.upstream = "http://127.0.0.1:9"  # discard port: nothing listens
    response = await stack.chat()
    assert response.status_code == 502
    assert response.json()["error"]["type"] == "bad_gateway"


# --- api.error


async def test_error_answers_without_calling_the_engine(stack: Stack) -> None:
    record = await stack.inject("api.error", status=503, retryAfter="1500ms")
    assert record.state is FaultState.ACTIVE
    response = await stack.chat()
    assert response.status_code == 503
    assert response.headers["retry-after"] == "2"
    assert response.json()["error"]["type"] == "service_unavailable"
    assert stack.engine.requests == []

    await stack.fcp.recover("t/f/1")
    assert (await stack.chat()).status_code == 200


async def test_error_custom_body(stack: Stack) -> None:
    await stack.inject("api.error", status=429, body="slow down")
    response = await stack.chat()
    assert (response.status_code, response.text) == (429, "slow down")
    assert "retry-after" not in response.headers


async def test_canary_requests_can_be_excluded(stack: Stack) -> None:
    await stack.inject("api.error", excludeCanary=True)
    assert (await stack.chat(canary=True)).status_code == 200
    assert (await stack.chat()).status_code == 503


async def test_path_model_and_header_selectors(stack: Stack) -> None:
    await stack.inject(
        "api.error", path="/v1/chat/*", model="fake-model", headerMatch={"X-Tenant": "a"}
    )
    tenant_a = {"X-Tenant": "a"}
    args = chat_args("x")
    response = await stack.http.post(stack.proxy_url + CHAT, json=args["json"], headers=tenant_a)
    assert response.status_code == 503
    # another tenant, another model, another path: untouched
    assert (await stack.chat()).status_code == 200
    other_model = chat_args("x", model="other")["json"]
    response = await stack.http.post(stack.proxy_url + CHAT, json=other_model, headers=tenant_a)
    assert response.status_code == 200
    completions = {"model": "fake-model", "prompt": "x"}
    response = await stack.http.post(
        stack.proxy_url + "/v1/completions", json=completions, headers=tenant_a
    )
    assert response.status_code == 200


async def test_probability_is_seeded(stack: Stack) -> None:
    await stack.inject("api.error", fault_id="t/p", seed=11, probability=0.5)
    statuses = [(await stack.chat()).status_code for _ in range(24)]
    expected = [503 if x < 0.5 else 200 for x in seeded_rng(11, "t/p").random(24)]
    assert statuses == expected
    assert 0 < statuses.count(503) < 24


# --- api.latency


async def test_latency_before_upstream(stack: Stack) -> None:
    await stack.inject("api.latency", delay="250ms")
    assert (await stack.chat()).status_code == 200
    assert stack.delays == [0.25]


async def test_latency_jitter_is_seeded_and_bounded(stack: Stack) -> None:
    await stack.inject("api.latency", fault_id="t/j", seed=3, delay="100ms", jitter="50ms")
    for _ in range(5):
        await stack.chat()
    expected = [0.1 + x for x in seeded_rng(3, "t/j").uniform(-0.05, 0.05, 5)]
    assert stack.delays == pytest.approx(expected)
    assert all(0.05 <= d <= 0.15 for d in stack.delays)


async def test_latency_between_chunks(stack: Stack) -> None:
    await stack.inject("api.latency", delay="40ms", where="between_chunks")
    kw = chat_args("Repeat exactly: a b c", stream=True)
    proxied = await _raw(stack.http, "POST", stack.proxy_url + CHAT, **kw)
    direct = await _raw(stack.http, "POST", stack.engine_url + CHAT, **kw)
    assert proxied == direct  # slower, never different
    assert stack.delays == [0.04] * (len(_events(direct[1])) - 1)
    # a response that is not a stream is not delayed
    stack.delays.clear()
    await stack.chat()
    assert stack.delays == []


async def test_real_latency_is_added(stack: Stack) -> None:
    stack.proxy.data._sleep = asyncio.sleep
    await stack.inject("api.latency", delay="300ms")
    started = time.perf_counter()
    await stack.chat()
    assert time.perf_counter() - started >= 0.28


# --- api.stream_cut


async def test_stream_cut_after_chunks(stack: Stack) -> None:
    kw = chat_args("Repeat exactly: one two three four", stream=True)
    full = (await _raw(stack.http, "POST", stack.engine_url + CHAT, **kw))[1]
    await stack.inject("api.stream_cut", afterChunks=2)
    got = await _events_until_cut(stack.http, stack.proxy_url + CHAT, **kw)
    assert got == b"".join(_events(full)[:2])
    # the stream_cut fault leaves responses that are not streams alone
    assert (await stack.chat()).status_code == 200


async def test_stream_cut_at_zero_sends_only_headers(stack: Stack) -> None:
    await stack.inject("api.stream_cut", afterChunks=0)
    kw = chat_args("Repeat exactly: x", stream=True)
    assert await _events_until_cut(stack.http, stack.proxy_url + CHAT, **kw) == b""


async def test_stream_stall_is_held_until_recovery(stack: Stack) -> None:
    await stack.inject("api.stream_cut", afterChunks=1, mode="stall")
    kw = chat_args("Repeat exactly: one two", stream=True)
    first = asyncio.Event()
    reader = asyncio.create_task(_events_until_cut(stack.http, stack.proxy_url + CHAT, first, **kw))
    await asyncio.wait_for(first.wait(), timeout=5)
    await asyncio.sleep(0.3)
    assert not reader.done()  # held open
    record = await stack.fcp.recover("t/f/1")
    assert record.state is FaultState.RECOVERED
    got = await asyncio.wait_for(reader, timeout=5)
    assert got.startswith(b"data: ")
    assert len(_events(got)) == 1


async def test_stalled_stream_ends_when_the_client_leaves(stack: Stack) -> None:
    await stack.inject("api.stream_cut", afterChunks=0, mode="stall")
    kw = chat_args("Repeat exactly: x", stream=True)
    with pytest.raises(httpx.ReadTimeout):
        await _read_stream(stack.http, stack.proxy_url + CHAT, bytearray(), timeout=0.5, **kw)
    # the proxy still answers, and the stall is not holding anything
    assert (await stack.chat()).status_code == 200


# --- FCP, guard, metrics


async def test_capabilities_list_the_proxy_faults(stack: Stack) -> None:
    caps = await stack.fcp.capabilities()
    assert sorted(caps.fault_types) == ["api.error", "api.latency", "api.stream_cut"]
    assert sorted(cls.info.type_name for cls in proxy_executors()) == sorted(caps.fault_types)


async def test_guard_refuses_a_target_outside_the_allow_list(
    make_stack: Callable[..., Any],
) -> None:
    stack: Stack = await make_stack(env={**LAB_ENV, "LLMCHAOS_ALLOWED_TARGETS": "vllm"})
    with pytest.raises(FcpError) as info:
        await stack.inject("api.error")
    assert info.value.status == 403
    assert (await stack.chat()).status_code == 200


async def test_bad_params_are_400(stack: Stack) -> None:
    with pytest.raises(FcpError) as info:
        await stack.inject("api.latency", delay="soon")
    assert info.value.status == 400


async def test_panic_releases_every_rule(stack: Stack) -> None:
    await stack.inject("api.error", fault_id="a")
    await stack.inject("api.latency", fault_id="b", delay="10ms")
    assert len(stack.proxy.rules) == 2
    result = await stack.fcp.panic()
    assert sorted(result.recovered) == ["a", "b"]
    assert len(stack.proxy.rules) == 0
    assert (await stack.chat()).status_code == 200


async def test_metrics(stack: Stack) -> None:
    await stack.chat(canary=True)
    await stack.chat()
    await stack.http.get(stack.proxy_url + "/v1/models")
    await stack.http.get(stack.proxy_url + "/health")
    await stack.inject("api.error")
    await stack.chat()
    transport = httpx.ASGITransport(app=stack.proxy.admin)
    async with httpx.AsyncClient(transport=transport, base_url="http://admin.test") as admin:
        text = (await admin.get("/metrics")).text
    route = 'route="/v1/chat/completions"'
    assert f'llmchaos_proxy_requests_total{{canary="true",code="200",{route}}} 1.0' in text
    assert f'llmchaos_proxy_requests_total{{canary="false",code="200",{route}}} 1.0' in text
    assert f'llmchaos_proxy_requests_total{{canary="false",code="503",{route}}} 1.0' in text
    assert 'canary="false",code="200",route="other"} 1.0' in text
    assert f"llmchaos_proxy_latency_seconds_count{{{route}}} 3.0" in text
    assert 'llmchaos_fault_active{injector="proxy",name="t/f/1",type="api.error"} 1.0' in text


async def test_audit_records_the_injection(stack: Stack, tmp_path: Any) -> None:
    await stack.inject("api.latency", delay="1s")
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    record = json.loads(lines[-1])
    assert record["faultType"] == "api.latency"
    assert record["result"] == "ok"


def test_config_from_env(tmp_path: Any) -> None:
    config = ProxyConfig.from_env(
        {
            "LLMCHAOS_PROXY_UPSTREAM": "http://vllm:8000",
            "LLMCHAOS_FCP_TOKEN": "t",
            "LLMCHAOS_PROXY_PORT": "18080",
            "LLMCHAOS_PROXY_FCP_PORT": "19401",
            "LLMCHAOS_RUNS_DIR": str(tmp_path),
        }
    )
    assert (config.upstream, config.host, config.port, config.admin_port) == (
        "http://vllm:8000",
        "127.0.0.1",
        18080,
        19401,
    )
    assert config.audit_path == tmp_path / "audit.jsonl"
    assert ProxyConfig.from_env({}).upstream == "http://localhost:8000"
