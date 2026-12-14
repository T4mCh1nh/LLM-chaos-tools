"""FCP client (LC-012): retries, problem decoding, heartbeat and the panic sender."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta

import httpx
import pytest
import respx

from llm_chaos.control import FcpClient, InjectRequest, panic_sender
from llm_chaos.errors import FcpError
from llm_chaos.faults.base import FaultState
from llm_chaos.safety import InjectorEndpoint, InjectorKind, run_panic

from .conftest import BASE_URL, TOKEN, Lab, inject_body

URL = "http://127.0.0.1:9410"
RECORD = {"id": "a/1", "type": "test.dummy", "state": "active"}


class FakeSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def _client(sleep: FakeSleep, retries: int = 3) -> FcpClient:
    return FcpClient(URL, TOKEN, retries=retries, backoff=0.1, sleep=sleep)


@respx.mock
async def test_retries_unavailable_then_succeeds() -> None:
    route = respx.delete(f"{URL}/v1/faults/a/1").mock(
        side_effect=[httpx.Response(503), httpx.Response(502), httpx.Response(200, json=RECORD)]
    )
    sleep = FakeSleep()
    async with _client(sleep) as client:
        record = await client.recover("a/1")
    assert record.state is FaultState.ACTIVE
    assert route.call_count == 3
    assert sleep.delays == [0.1, 0.2]
    assert route.calls[0].request.headers["authorization"] == f"Bearer {TOKEN}"


@respx.mock
async def test_connection_errors_are_retried_then_raised() -> None:
    route = respx.get(f"{URL}/v1/healthz").mock(side_effect=httpx.ConnectError("refused"))
    sleep = FakeSleep()
    async with _client(sleep, retries=2) as client:
        with pytest.raises(FcpError, match="refused") as info:
            await client.healthz()
    assert route.call_count == 3
    assert info.value.status is None


@respx.mock
async def test_500_is_an_answer_not_retried() -> None:
    problem = {"type": "x", "title": "Injection failed", "status": 500, "detail": "boom"}
    route = respx.post(f"{URL}/v1/faults").mock(return_value=httpx.Response(500, json=problem))
    async with _client(FakeSleep()) as client:
        with pytest.raises(FcpError, match="Injection failed: boom") as info:
            await client.inject(InjectRequest.model_validate(inject_body("a/1")))
    assert route.call_count == 1
    assert (info.value.status, info.value.title) == (500, "Injection failed")


@respx.mock
async def test_retry_budget_ends_on_the_last_status() -> None:
    respx.get(f"{URL}/v1/faults").mock(return_value=httpx.Response(503, text="busy"))
    async with _client(FakeSleep(), retries=1) as client:
        with pytest.raises(FcpError, match="503: busy"):
            await client.list_faults()


@respx.mock
async def test_non_json_success_is_an_error() -> None:
    respx.get(f"{URL}/v1/capabilities").mock(return_value=httpx.Response(200, text="<html>"))
    async with _client(FakeSleep()) as client:
        with pytest.raises(FcpError, match="not JSON"):
            await client.capabilities()


def test_negative_retries_are_refused() -> None:
    with pytest.raises(ValueError, match="retries"):
        FcpClient(URL, TOKEN, retries=-1)


@respx.mock
async def test_fault_ids_are_quoted_in_paths() -> None:
    route = respx.get(f"{URL}/v1/faults/exp/a%20b").mock(
        return_value=httpx.Response(200, json=RECORD)
    )
    async with _client(FakeSleep()) as client:
        await client.get_fault("exp/a b")
    assert route.called


async def test_round_trip_against_the_server(lab: Lab) -> None:
    request = InjectRequest.model_validate(inject_body("rt/1", level=5))
    record = await lab.client.inject(request)
    assert record.state is FaultState.ACTIVE
    assert (await lab.client.inject(request)) == record  # idempotent retry
    assert (await lab.client.get_fault("rt/1")).details["level"] == 5
    renewed = await lab.client.renew_lease("rt/1", timedelta(seconds=30))
    assert renewed.lease_expires_at == lab.clock.now() + timedelta(seconds=30)
    assert (await lab.client.recover("rt/1")).state is FaultState.RECOVERED
    with pytest.raises(FcpError) as info:
        await lab.client.get_fault("nope")
    assert info.value.status == 404


async def test_heartbeat_renews_until_stopped(lab: Lab) -> None:
    await lab.client.inject(InjectRequest.model_validate(inject_body("hb/1")))
    stop = asyncio.Event()
    beat = asyncio.create_task(lab.client.heartbeat("hb/1", timedelta(milliseconds=150), stop))
    await asyncio.sleep(0.4)  # interval 50 ms
    stop.set()
    await asyncio.wait_for(beat, timeout=2)
    lease = lab.service.leases.get("hb/1")
    assert lease is not None
    assert lease.renewals >= 2
    assert lease.ttl == timedelta(milliseconds=150)


async def test_heartbeat_ends_when_the_fault_is_gone(lab: Lab) -> None:
    await lab.client.inject(InjectRequest.model_validate(inject_body("hb/2")))
    await lab.client.recover("hb/2")
    with pytest.raises(FcpError) as info:
        await lab.client.heartbeat("hb/2", timedelta(milliseconds=60), asyncio.Event())
    assert info.value.status == 409


@respx.mock
async def test_heartbeat_survives_a_transient_failure() -> None:
    stop = asyncio.Event()
    calls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if len(calls) == 1:
            raise httpx.ConnectError("down")
        stop.set()  # the beat after the failure got through
        return httpx.Response(200, json=RECORD)

    respx.post(f"{URL}/v1/faults/a/1/lease").mock(side_effect=answer)
    async with FcpClient(URL, TOKEN, retries=0) as client:
        await asyncio.wait_for(client.heartbeat("a/1", timedelta(milliseconds=90), stop), timeout=3)
    assert len(calls) == 2


async def test_panic_sender_with_run_panic(make_lab: Callable[..., Lab]) -> None:
    lab = make_lab()
    for n in range(2):
        await lab.client.inject(InjectRequest.model_validate(inject_body(f"p/{n}")))
    send = panic_sender(TOKEN, transport=httpx.ASGITransport(app=lab.app), retries=0)
    endpoint = InjectorEndpoint(name="proxy", kind=InjectorKind.PROXY, url=BASE_URL)
    report = await run_panic([endpoint], send)
    assert report.ok
    assert sorted(report.recovered) == ["p/0", "p/1"]
    assert lab.runtime.active == set()


async def test_panic_sender_raises_when_a_recovery_failed(make_lab: Callable[..., Lab]) -> None:
    lab = make_lab()
    await lab.client.inject(InjectRequest.model_validate(inject_body("p/x")))
    lab.runtime.recover_failures = 1
    send = panic_sender(TOKEN, transport=httpx.ASGITransport(app=lab.app), retries=0)
    endpoint = InjectorEndpoint(name="proxy", kind=InjectorKind.PROXY, url=BASE_URL)
    report = await run_panic([endpoint], send)
    assert not report.ok
    assert "p/x" in str(report.outcomes[0].error)
