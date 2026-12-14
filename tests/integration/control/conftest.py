"""An in-process FCP server with a dummy executor, a manual clock and a test audit log."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from llm_chaos.control import (
    FcpClient,
    FcpServerConfig,
    FcpService,
    InlineDispatcher,
    create_fcp_app,
)
from llm_chaos.control.dispatch import Dispatcher
from llm_chaos.errors import FaultRejectedError, InjectionFailedError
from llm_chaos.faults.base import (
    Fault,
    FaultHandle,
    FaultParams,
    FaultStatus,
    FaultTypeInfo,
    Injector,
)
from llm_chaos.safety import AuditLog, LabGuard, ManualClock

TOKEN = "test-token"
BASE_URL = "http://fcp.test"
LAB_ENV = {"LLMCHAOS_LAB_MODE": "1", "LLMCHAOS_ALLOWED_TARGETS": "localhost"}


@dataclass
class Runtime:
    """What the dummy executor changes, so tests can see injections and recoveries."""

    active: set[str] = field(default_factory=set)
    injects: list[str] = field(default_factory=list)
    recovers: list[str] = field(default_factory=list)
    recover_failures: int = 0  # how many next recover calls raise


class DummyParams(FaultParams):
    level: int = 1
    reject: bool = False
    fail_inject: bool = False
    crash_validate: bool = False
    broken_status: bool = False


DUMMY = FaultTypeInfo(
    type_name="test.dummy",
    catalog_id="F-TEST-01",
    params_model=DummyParams,
    injector=Injector.PROXY,
    summary="A fault that only marks itself active in the runtime.",
)


class DummyFault(Fault[DummyParams]):
    info = DUMMY

    def validate(self) -> None:
        if self.params.reject:
            raise FaultRejectedError("the dummy target refuses this fault")
        if self.params.crash_validate:
            raise RuntimeError("a bug in the pre-checks")

    def inject(self, handle: FaultHandle) -> None:
        runtime: Runtime = self.ctx.runtime
        runtime.injects.append(handle.fault_id)
        handle.undo = handle.fault_id  # recorded before the change
        runtime.active.add(handle.fault_id)
        if self.params.fail_inject:
            raise InjectionFailedError("the dummy failed half-way")
        handle.details = {"level": self.params.level, "draw": int(self.ctx.rng.integers(1000))}

    def recover(self, handle: FaultHandle) -> None:
        runtime: Runtime = self.ctx.runtime
        runtime.recovers.append(handle.fault_id)
        if runtime.recover_failures:
            runtime.recover_failures -= 1
            raise RuntimeError("the dummy cannot recover yet")
        if handle.undo is not None:
            runtime.active.discard(handle.undo)
        handle.recovered = True

    def status(self, handle: FaultHandle) -> FaultStatus:
        if self.params.broken_status:
            raise RuntimeError("status is broken")
        return super().status(handle)


@dataclass
class Lab:
    """Everything a test needs: the app, its service, the clock, the runtime and a client."""

    app: FastAPI
    service: FcpService
    clock: ManualClock
    runtime: Runtime
    audit: AuditLog
    client: FcpClient
    http: httpx.AsyncClient


def make_config(**overrides: object) -> FcpServerConfig:
    values: dict[str, object] = {
        "injector": "proxy",
        "version": "0.1.0-test",
        "token": TOKEN,
        "guard_target": "http://localhost:8000",
        "actor": "tester@lab",
    }
    values.update(overrides)
    return FcpServerConfig(**values)  # type: ignore[arg-type]


@pytest.fixture
def make_lab(tmp_path: Path) -> Callable[..., Lab]:
    def build(
        *,
        env: dict[str, str] | None = None,
        dispatcher: Dispatcher | None = None,
        **config: object,
    ) -> Lab:
        clock = ManualClock()
        runtime = Runtime()
        audit = AuditLog(tmp_path / "audit.jsonl", fsync=False)
        app = create_fcp_app(
            make_config(**config),
            [DummyFault],
            guard=LabGuard(LAB_ENV if env is None else env),
            clock=clock,
            dispatcher=dispatcher or InlineDispatcher(),
            audit=audit,
            runtime=runtime,
        )
        transport = httpx.ASGITransport(app=app)
        client = FcpClient(BASE_URL, TOKEN, transport=transport, retries=0)
        http = httpx.AsyncClient(transport=transport, base_url=BASE_URL)
        return Lab(app, app.state.fcp, clock, runtime, audit, client, http)

    return build


@pytest.fixture
def lab(make_lab: Callable[..., Lab]) -> Lab:
    return make_lab()


def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def inject_body(fault_id: str = "exp/f/1", **params: object) -> dict[str, object]:
    return {
        "id": fault_id,
        "type": "test.dummy",
        "params": params,
        "ttl": "60s",
        "seed": 7,
        "experiment": "exp",
    }
