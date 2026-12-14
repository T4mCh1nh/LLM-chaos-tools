"""FCP server (LC-012): every route and status of docs/03, on a manual clock, no network."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from datetime import timedelta
from typing import TypeVar

import pytest

from llm_chaos.control import (
    PROBLEM_CONTENT_TYPE,
    FaultRecord,
    FcpServerConfig,
    FcpService,
    InjectRequest,
    InlineDispatcher,
    create_fcp_app,
)
from llm_chaos.faults.base import FaultState
from llm_chaos.safety import LabGuard, read_audit_log

from .conftest import LAB_ENV, DummyFault, Lab, Runtime, auth, inject_body, make_config

T = TypeVar("T")


async def _post(lab: Lab, body: dict[str, object]) -> tuple[int, dict[str, object]]:
    response = await lab.http.post("/v1/faults", json=body, headers=auth())
    return response.status_code, response.json()


def _problem_slug(body: dict[str, object]) -> str:
    return str(body["type"]).rsplit("/", 1)[-1]


# --- identity and auth ------------------------------------------------------------------


async def test_healthz_needs_no_token(lab: Lab) -> None:
    response = await lab.http.get("/v1/healthz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "injector": "proxy",
        "version": "0.1.0-test",
        "rank": None,
    }


async def test_capabilities(make_lab: Callable[..., Lab]) -> None:
    lab = make_lab(features={"cudaGraphs": True}, rank=0)
    caps = await lab.client.capabilities()
    assert caps.fault_types == ["test.dummy"]
    assert caps.features == {"cudaGraphs": True}
    assert (await lab.client.healthz()).rank == 0


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic test-token"}]
)
async def test_missing_or_bad_token_is_401(lab: Lab, headers: dict[str, str]) -> None:
    response = await lab.http.post("/v1/faults", json=inject_body(), headers=headers)
    assert response.status_code == 401
    assert response.headers["content-type"] == PROBLEM_CONTENT_TYPE
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["status"] == 401
    assert lab.runtime.injects == []


def test_empty_token_is_refused() -> None:
    with pytest.raises(ValueError, match="token"):
        make_config(token="  ")


# --- inject ---------------------------------------------------------------------------------


async def test_inject_is_idempotent_on_id(lab: Lab) -> None:
    status, first = await _post(lab, inject_body(level=3))
    assert status == 201
    assert first["state"] == "active"
    assert first["details"]["level"] == 3
    assert first["leaseExpiresAt"] == "2027-01-01T00:01:00Z"
    status, again = await _post(lab, inject_body(level=3))
    assert status == 200
    assert again == first
    assert lab.runtime.injects == ["exp/f/1"]


async def test_same_id_with_another_request_is_409(lab: Lab) -> None:
    await _post(lab, inject_body(level=3))
    status, body = await _post(lab, inject_body(level=4))
    assert status == 409
    assert _problem_slug(body) == "fault-conflict"
    assert lab.runtime.injects == ["exp/f/1"]


async def test_seed_makes_choices_reproducible(make_lab: Callable[..., Lab]) -> None:
    draws = []
    for _ in range(2):
        lab = make_lab()
        _, body = await _post(lab, inject_body())
        draws.append(body["details"]["draw"])
    assert draws[0] == draws[1]


async def test_unsupported_type_is_422(lab: Lab) -> None:
    status, body = await _post(lab, {**inject_body(), "type": "model.kv_bitflip"})
    assert status == 422
    assert _problem_slug(body) == "unsupported-fault-type"
    assert "test.dummy" in str(body["detail"])


async def test_invalid_params_are_400_and_audited(lab: Lab) -> None:
    status, body = await _post(lab, inject_body(level="high"))
    assert status == 400
    assert _problem_slug(body) == "fault-rejected"
    [record] = read_audit_log(lab.audit.path)
    assert (record.action, record.result) == ("inject", "rejected")
    status, _ = await _post(lab, inject_body(level=2))  # the id stays free
    assert status == 201


async def test_executor_pre_check_rejection_is_400(lab: Lab) -> None:
    status, body = await _post(lab, inject_body(reject=True))
    assert status == 400
    assert "refuses" in str(body["detail"])
    assert lab.runtime.injects == []
    with pytest.raises(Exception, match="404"):
        await lab.client.get_fault("exp/f/1")


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"LLMCHAOS_LAB_MODE": "1", "LLMCHAOS_ALLOWED_TARGETS": "lab-gpu"},
    ],
)
async def test_lab_guard_refusal_is_403(make_lab: Callable[..., Lab], env: dict[str, str]) -> None:
    lab = make_lab(env=env)
    status, body = await _post(lab, inject_body())
    assert status == 403
    assert _problem_slug(body) == "guard-refused"
    assert lab.runtime.injects == []
    [record] = read_audit_log(lab.audit.path)
    assert record.result == "rejected"
    assert record.reason


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"id": "x", "type": "test.dummy", "seed": 1}, "ttl"),
        ({**inject_body(), "ttl": "60"}, "ttl"),
        ({**inject_body(), "ttl": "0s"}, "ttl"),
        ({**inject_body(), "id": "x/lease"}, "lease"),
        ({**inject_body(), "id": "has space"}, "id"),
        ({**inject_body(), "extra": 1}, "extra"),
    ],
)
async def test_malformed_request_is_400(lab: Lab, body: dict[str, object], fragment: str) -> None:
    status, problem = await _post(lab, body)
    assert status == 400
    assert _problem_slug(problem) == "invalid-request"
    assert fragment in str(problem["detail"])


async def test_failed_injection_is_500_and_recovered(lab: Lab) -> None:
    status, body = await _post(lab, inject_body(fail_inject=True))
    assert status == 500
    assert _problem_slug(body) == "injection-failed"
    assert lab.runtime.active == set()  # the partial change was undone
    record = await lab.client.get_fault("exp/f/1")
    assert record.state is FaultState.FAILED
    assert record.error is not None
    assert "half-way" in record.error
    assert record.recovered_at is not None
    assert lab.service.leases.get("exp/f/1") is None
    results = [(r.action, r.result) for r in read_audit_log(lab.audit.path)]
    assert results == [("inject", "failed"), ("recover", "ok")]


async def test_crash_in_pre_checks_is_500_and_frees_the_id(lab: Lab) -> None:
    status, body = await _post(lab, inject_body(crash_validate=True))
    assert status == 500
    assert "pre-checks failed" in str(body["detail"])
    assert lab.runtime.injects == []
    assert lab.service.list_faults() == []


async def test_failed_injection_whose_recovery_fails_is_retried(lab: Lab) -> None:
    lab.runtime.recover_failures = 1
    status, _ = await _post(lab, inject_body(fail_inject=True))
    assert status == 500
    assert "exp/f/1" in lab.runtime.active  # the undo has not happened yet
    assert lab.service.leases.get("exp/f/1") is not None  # so the lease stays
    outcomes = await lab.service.leases.reap()
    assert [o.ok for o in outcomes] == [True]
    assert lab.runtime.active == set()
    assert lab.service.get_fault("exp/f/1").state is FaultState.FAILED


async def test_status_errors_fall_back_to_handle_details(lab: Lab) -> None:
    status, body = await _post(lab, inject_body(broken_status=True))
    assert status == 201
    assert body["details"]["level"] == 1


async def test_audit_write_failure_does_not_fail_the_request(
    make_lab: Callable[..., Lab], caplog: pytest.LogCaptureFixture
) -> None:
    lab = make_lab()
    lab.audit.path.mkdir()  # appending to a directory fails
    status, _ = await _post(lab, inject_body())
    assert status == 201
    assert "cannot write the audit record" in caplog.text


# --- read, lease, recover ----------------------------------------------------------------


async def test_ids_with_slashes_and_listing(lab: Lab) -> None:
    await _post(lab, inject_body("kv-bitflip-silent/flip-kv/1"))
    await _post(lab, inject_body("kv-bitflip-silent/flip-kv/2"))
    record = await lab.client.get_fault("kv-bitflip-silent/flip-kv/1")
    assert record.id == "kv-bitflip-silent/flip-kv/1"
    assert [r.id for r in await lab.client.list_faults()] == [
        "kv-bitflip-silent/flip-kv/1",
        "kv-bitflip-silent/flip-kv/2",
    ]


async def test_lease_heartbeat_extends_from_now(lab: Lab) -> None:
    await _post(lab, inject_body())
    lab.clock.advance(timedelta(seconds=50))
    record = await lab.client.renew_lease("exp/f/1")
    assert record.lease_expires_at == lab.clock.now() + timedelta(seconds=60)
    record = await lab.client.renew_lease("exp/f/1", timedelta(seconds=20))
    assert record.lease_expires_at == lab.clock.now() + timedelta(seconds=20)
    response = await lab.http.post("/v1/faults/exp/f/1/lease", headers=auth())  # no body
    assert response.status_code == 200


async def test_lease_expiry_recovers_on_its_own(lab: Lab) -> None:
    await _post(lab, inject_body())
    lab.clock.advance(timedelta(seconds=61))
    outcomes = await lab.service.leases.reap()
    assert [o.ok for o in outcomes] == [True]
    record = await lab.client.get_fault("exp/f/1")
    assert record.state is FaultState.RECOVERED
    assert record.recovery_reason == "ttl"
    assert record.lease_expires_at is None
    assert lab.runtime.active == set()
    response = await lab.http.post("/v1/faults/exp/f/1/lease", json={}, headers=auth())
    assert response.status_code == 409  # a late heartbeat never revives a fault


async def test_expired_but_not_yet_reaped_lease_cannot_be_renewed(lab: Lab) -> None:
    await _post(lab, inject_body())
    lab.clock.advance(timedelta(seconds=61))
    response = await lab.http.post("/v1/faults/exp/f/1/lease", json={}, headers=auth())
    assert response.status_code == 409
    assert "expired" in response.json()["detail"]


async def test_ttl_is_capped_by_max_ttl(lab: Lab) -> None:
    status, body = await _post(lab, {**inject_body(), "ttl": "2h"})
    assert status == 201
    assert body["leaseExpiresAt"] == "2027-01-01T00:30:00Z"  # DEFAULT_MAX_TTL


async def test_delete_recovers_and_is_idempotent(lab: Lab) -> None:
    await _post(lab, inject_body())
    first = await lab.client.recover("exp/f/1")
    second = await lab.client.recover("exp/f/1")
    assert first.state is FaultState.RECOVERED
    assert first.recovery_reason == "delete"
    assert second == first
    assert lab.runtime.recovers == ["exp/f/1"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/faults/nope"),
        ("DELETE", "/v1/faults/nope"),
        ("POST", "/v1/faults/nope/lease"),
    ],
)
async def test_unknown_id_is_404(lab: Lab, method: str, path: str) -> None:
    response = await lab.http.request(method, path, headers=auth())
    assert response.status_code == 404
    assert response.json()["instance"] == path


async def test_failed_recovery_is_500_then_retried_by_the_reaper(lab: Lab) -> None:
    await _post(lab, inject_body())
    lab.runtime.recover_failures = 1
    response = await lab.http.delete("/v1/faults/exp/f/1", headers=auth())
    assert response.status_code == 500
    assert _problem_slug(response.json()) == "recovery-failed"
    record = await lab.client.get_fault("exp/f/1")
    assert record.state is FaultState.FAILED
    assert "exp/f/1" in lab.runtime.active
    outcomes = await lab.service.leases.reap()
    assert [o.ok for o in outcomes] == [True]
    record = await lab.client.get_fault("exp/f/1")
    assert record.state is FaultState.RECOVERED
    assert record.error is None
    assert lab.runtime.active == set()


async def test_recover_waits_for_an_injection_in_progress(make_lab: Callable[..., Lab]) -> None:
    gate = asyncio.Event()

    class GatedDispatcher:
        async def run(self, fn: Callable[[], T]) -> T:
            if getattr(fn, "__name__", "") == "<lambda>" and not gate.is_set():
                await gate.wait()  # hold inject() until the test opens the gate
            return fn()

    lab = make_lab(dispatcher=GatedDispatcher())
    inject = asyncio.create_task(_post(lab, inject_body()))
    for _ in range(100):
        if lab.service.list_faults():
            break
        await asyncio.sleep(0.01)
    assert lab.service.get_fault("exp/f/1").state is FaultState.INJECTING
    delete = asyncio.create_task(lab.http.delete("/v1/faults/exp/f/1", headers=auth()))
    await asyncio.sleep(0.01)
    assert lab.runtime.recovers == []  # recovery waits for the injection to settle
    gate.set()
    status, _ = await inject
    response = await delete
    assert status == 201
    assert response.status_code == 200
    assert lab.runtime.injects == ["exp/f/1"]
    assert lab.runtime.recovers == ["exp/f/1"]
    assert lab.runtime.active == set()


# --- panic, metrics, audit, lifespan -----------------------------------------------------


async def test_panic_recovers_everything(lab: Lab) -> None:
    for n in range(3):
        await _post(lab, inject_body(f"exp/f/{n}"))
    await lab.client.recover("exp/f/0")
    result = await lab.client.panic()
    assert sorted(result.recovered) == ["exp/f/1", "exp/f/2"]
    assert result.failed == []
    assert lab.runtime.active == set()
    records = {r.id: r for r in await lab.client.list_faults()}
    assert records["exp/f/2"].recovery_reason == "panic"
    panic = [r for r in read_audit_log(lab.audit.path) if r.action == "panic"]
    assert len(panic) == 1
    assert panic[0].details == {"recovered": result.recovered}


async def test_panic_reports_failures(lab: Lab) -> None:
    await _post(lab, inject_body())
    lab.runtime.recover_failures = 1
    result = await lab.client.panic()
    assert result.failed == ["exp/f/1"]
    [panic] = [r for r in read_audit_log(lab.audit.path) if r.action == "panic"]
    assert panic.result == "failed"


async def test_metrics(lab: Lab) -> None:
    await _post(lab, inject_body("a/1"))
    await _post(lab, inject_body("a/2", reject=True))
    await lab.client.recover("a/1")
    response = await lab.http.get("/metrics")  # no token: Prometheus scrapes it
    assert response.status_code == 200
    text = response.text
    assert 'llmchaos_fault_active{injector="proxy",name="a/1",type="test.dummy"} 0.0' in text
    assert 'llmchaos_fault_injections_total{result="ok",type="test.dummy"} 1.0' in text
    assert 'llmchaos_fault_injections_total{result="rejected",type="test.dummy"} 1.0' in text
    assert 'llmchaos_fault_recoveries_total{reason="delete",type="test.dummy"} 1.0' in text


async def test_audit_records_inject_and_recover(lab: Lab) -> None:
    await _post(lab, inject_body(level=2))
    await lab.client.recover("exp/f/1")
    inject, recover = read_audit_log(lab.audit.path)
    assert (inject.action, inject.result, inject.component) == ("inject", "ok", "proxy")
    assert inject.params == {"level": 2}
    assert inject.seed == 7
    assert inject.experiment == "exp"
    assert inject.target == "http://localhost:8000"
    assert (recover.action, recover.reason) == ("recover", "delete")


async def test_lifespan_runs_the_reaper_and_recovers_on_shutdown() -> None:
    runtime = Runtime()
    config = make_config(lease_poll_interval=timedelta(milliseconds=10))
    app = create_fcp_app(
        config,
        [DummyFault],
        guard=LabGuard(LAB_ENV),
        dispatcher=InlineDispatcher(),
        runtime=runtime,
    )
    service: FcpService = app.state.fcp
    async with app.router.lifespan_context(app):
        short = InjectRequest.model_validate({**inject_body("s/1"), "ttl": "50ms"})
        long = InjectRequest.model_validate({**inject_body("s/2"), "ttl": "60s"})
        await service.inject(short)
        await service.inject(long)
        # Wait on a real deadline: on Windows a sleep shorter than the clock tick (~16 ms)
        # returns at once, so counting iterations would not measure time.
        deadline = time.monotonic() + 5
        while service.get_fault("s/1").state is not FaultState.RECOVERED:
            assert time.monotonic() < deadline, "the reaper did not recover the expired fault"
            await asyncio.sleep(0.05)
        assert service.get_fault("s/1").recovery_reason == "ttl"
        assert service.get_fault("s/2").state is FaultState.ACTIVE
    assert service.get_fault("s/2").recovery_reason == "panic"
    assert runtime.active == set()


def test_record_json_uses_camel_case() -> None:
    record = FaultRecord(id="a", type="t", state=FaultState.ACTIVE)
    assert "leaseExpiresAt" in json.loads(record.model_dump_json(by_alias=True))


def test_two_executors_for_one_type_are_refused() -> None:
    config: FcpServerConfig = make_config()
    with pytest.raises(ValueError, match="two executors"):
        FcpService(config, [DummyFault, DummyFault])
