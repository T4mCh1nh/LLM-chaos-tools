"""Panic coordinator (LC-013): endpoint discovery and a fan-out that never stops early.

The HTTP call is a fake sender: no network.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest

from llm_chaos.safety.audit import AuditAction, AuditLog, AuditResult
from llm_chaos.safety.clock import ManualClock
from llm_chaos.safety.errors import PanicConfigError
from llm_chaos.safety.guard import LAB_MODE_ENV
from llm_chaos.safety.panic import (
    ENGINE_PORT_BASE_ENV,
    NODE_AGENT_PORT_ENV,
    PROXY_PORT_ENV,
    TP_SIZE_ENV,
    InjectorEndpoint,
    InjectorKind,
    endpoints_from_env,
    run_panic,
)

LAB_ENV = {
    PROXY_PORT_ENV: "9401",
    NODE_AGENT_PORT_ENV: "9402",
    ENGINE_PORT_BASE_ENV: "9410",
    TP_SIZE_ENV: "2",
}


# --- Endpoints from .env ---


def test_endpoints_from_the_lab_env() -> None:
    endpoints = endpoints_from_env(LAB_ENV)

    assert [(e.name, e.kind, e.url) for e in endpoints] == [
        ("proxy", InjectorKind.PROXY, "http://127.0.0.1:9401"),
        ("node", InjectorKind.NODE, "http://127.0.0.1:9402"),
        ("engine-0", InjectorKind.ENGINE, "http://127.0.0.1:9410"),
        ("engine-1", InjectorKind.ENGINE, "http://127.0.0.1:9411"),
    ]


def test_unset_injectors_are_skipped_and_tp_defaults_to_one() -> None:
    assert endpoints_from_env({ENGINE_PORT_BASE_ENV: "9410"}) == [
        InjectorEndpoint(name="engine-0", kind=InjectorKind.ENGINE, url="http://127.0.0.1:9410")
    ]
    assert endpoints_from_env({PROXY_PORT_ENV: " ", TP_SIZE_ENV: "4"}) == []


def test_ipv6_host_is_bracketed() -> None:
    (endpoint,) = endpoints_from_env({NODE_AGENT_PORT_ENV: "9402"}, host="::1")

    assert endpoint.url == "http://[::1]:9402"


def test_default_environment_is_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in LAB_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(PROXY_PORT_ENV, "9401")

    assert [e.name for e in endpoints_from_env()] == ["proxy"]


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({PROXY_PORT_ENV: "abc"}, "is not a port"),
        ({NODE_AGENT_PORT_ENV: "0"}, "is not a port"),
        ({NODE_AGENT_PORT_ENV: "70000"}, "is not a port"),
        ({ENGINE_PORT_BASE_ENV: "9410", TP_SIZE_ENV: "two"}, "tensor-parallel size"),
        ({ENGINE_PORT_BASE_ENV: "9410", TP_SIZE_ENV: "0"}, "tensor-parallel size"),
        ({ENGINE_PORT_BASE_ENV: "65535", TP_SIZE_ENV: "2"}, "passes port 65535"),
    ],
)
def test_bad_settings_name_the_variable(env: dict[str, str], message: str) -> None:
    with pytest.raises(PanicConfigError, match=message):
        endpoints_from_env(env)


# --- Fan-out ---


class FakeSender:
    """Stands in for FcpClient: answers per URL, or raises for URLs listed in ``down``."""

    def __init__(self, recovered: dict[str, list[str]], down: set[str] | None = None) -> None:
        self.recovered = recovered
        self.down = down or set()
        self.calls: list[str] = []
        self.in_flight = 0
        self.max_in_flight = 0

    async def __call__(self, endpoint: InjectorEndpoint) -> list[str]:
        self.calls.append(endpoint.name)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        await asyncio.sleep(0)  # a yield, not a wait: lets the other calls start
        self.in_flight -= 1
        if endpoint.url in self.down:
            raise ConnectionError(f"connection refused: {endpoint.url}")
        return self.recovered.get(endpoint.url, [])


async def test_panic_reaches_every_injector_at_once() -> None:
    endpoints = endpoints_from_env(LAB_ENV)
    sender = FakeSender({"http://127.0.0.1:9410": ["kv/1"], "http://127.0.0.1:9411": ["kv/2"]})

    report = await run_panic(endpoints, sender)

    assert report.ok
    assert sender.calls == ["proxy", "node", "engine-0", "engine-1"]
    assert sender.max_in_flight == 4
    assert report.recovered == ["kv/1", "kv/2"]


async def test_one_unreachable_injector_does_not_stop_the_others(
    caplog: pytest.LogCaptureFixture,
) -> None:
    endpoints = endpoints_from_env(LAB_ENV)
    sender = FakeSender({"http://127.0.0.1:9411": ["kv/2"]}, down={"http://127.0.0.1:9402"})

    with caplog.at_level(logging.ERROR, logger="llm_chaos.safety.panic"):
        report = await run_panic(endpoints, sender)

    assert not report.ok
    assert [(o.endpoint.name, o.ok) for o in report.outcomes] == [
        ("proxy", True),
        ("node", False),
        ("engine-0", True),
        ("engine-1", True),
    ]
    assert report.outcomes[1].error == "ConnectionError: connection refused: http://127.0.0.1:9402"
    assert report.recovered == ["kv/2"]
    assert caplog.records[-1].__dict__["injector"] == "node"


async def test_panic_with_no_injector_is_an_error_not_a_success() -> None:
    with pytest.raises(PanicConfigError, match="no injector"):
        await run_panic([], FakeSender({}))


async def test_panic_ignores_the_lab_guard() -> None:
    # Lab mode is off in this environment: panic must still go out, because it only undoes.
    endpoints = endpoints_from_env({**LAB_ENV, LAB_MODE_ENV: "0"})

    report = await run_panic(endpoints, FakeSender({}))

    assert report.ok
    assert len(report.outcomes) == 4


async def test_panic_writes_one_audit_record_per_injector(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl", fsync=False)
    clock = ManualClock(datetime(2027, 2, 1, tzinfo=UTC))
    endpoints = endpoints_from_env({PROXY_PORT_ENV: "9401", NODE_AGENT_PORT_ENV: "9402"})
    sender = FakeSender({"http://127.0.0.1:9401": ["lat/1"]}, down={"http://127.0.0.1:9402"})

    await run_panic(endpoints, sender, audit=log, actor="alice@lab", component="cli", clock=clock)

    records = log.read()
    assert [(r.action, r.result, r.target) for r in records] == [
        (AuditAction.PANIC, AuditResult.OK, "http://127.0.0.1:9401"),
        (AuditAction.PANIC, AuditResult.FAILED, "http://127.0.0.1:9402"),
    ]
    assert records[0].details == {"injector": "proxy", "recovered": ["lat/1"]}
    assert records[0].actor == "alice@lab"
    assert records[0].ts == clock.now()
    assert records[1].error is not None


async def test_audit_failure_does_not_hide_the_panic_result(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    unwritable = tmp_path / "audit.jsonl"
    unwritable.mkdir()
    endpoints = endpoints_from_env({PROXY_PORT_ENV: "9401"})

    with caplog.at_level(logging.ERROR, logger="llm_chaos.safety.panic"):
        report = await run_panic(endpoints, FakeSender({}), audit=AuditLog(unwritable))

    assert report.ok
    assert "audit record was not written" in caplog.text
