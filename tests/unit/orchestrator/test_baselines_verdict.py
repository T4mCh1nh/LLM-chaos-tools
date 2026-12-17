"""Classic baselines B1/B2, the alert book and the run verdict (LC-024)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import TypeAdapter

from llm_chaos.observability.events import AlertCleared, AlertFired, Event, PhaseChanged
from llm_chaos.observability.health import check_health
from llm_chaos.observability.prometheus import PrometheusClient
from llm_chaos.orchestrator.baselines import (
    B1_HEALTH,
    B2_ERROR_RATE,
    B2_P99_LATENCY,
    ERROR_RATE_QUERY,
    AlertBook,
    ClassicMonitor,
    p99_query,
)
from llm_chaos.orchestrator.summary import AlertSummary, FaultSummary, RunSummary
from llm_chaos.orchestrator.verdict import NO_ALERT_NOTE, SILENT_NOTE, decide

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


# --- the verdict ---------------------------------------------------------------------------


def _summary(**changes: Any) -> RunSummary:
    fault = FaultSummary(name="f", type="api.latency", injector="proxy", fault_id="e/f/1")
    fault.injected_at = T0
    data: dict[str, Any] = {
        "experiment": "e",
        "run_id": "1",
        "seed": 1,
        "started_at": T0 - timedelta(minutes=1),
        "faults": [fault],
    }
    data.update(changes)
    return RunSummary(**data)


def _alert(detector: str, after_s: float) -> AlertSummary:
    return AlertSummary(detector=detector, target="t", fired_at=T0 + timedelta(seconds=after_s))


def test_aborted_runs_are_aborted_whatever_fired() -> None:
    summary = _summary(outcome="aborted", classic_alerts=[_alert(B1_HEALTH, 1)])
    assert decide(summary) == ("ABORTED", None)


def test_a_classic_alert_after_injection_is_loud() -> None:
    summary = _summary(classic_alerts=[_alert(B1_HEALTH, 3)], canary_alerts=[_alert("g", 1)])
    assert decide(summary) == ("LOUD_DETECTED", None)


def test_only_a_canary_alert_is_silent_detected() -> None:
    assert decide(_summary(canary_alerts=[_alert("g", 0)])) == ("SILENT_DETECTED", SILENT_NOTE)


def test_no_alert_has_no_verdict_yet() -> None:
    assert decide(_summary()) == (None, NO_ALERT_NOTE)


def test_alerts_that_fired_before_the_injection_do_not_count() -> None:
    early = _summary(classic_alerts=[_alert(B1_HEALTH, -5)], canary_alerts=[_alert("g", -1)])
    assert decide(early) == (None, NO_ALERT_NOTE)
    later = _summary(classic_alerts=[_alert(B1_HEALTH, -5), _alert(B1_HEALTH, 2)])
    assert decide(later) == ("LOUD_DETECTED", None)


@pytest.mark.parametrize("outcome", ["dry_run", "precheck_failed"])
def test_runs_that_did_not_inject_have_no_verdict(outcome: str) -> None:
    verdict, note = decide(_summary(outcome=outcome))
    assert verdict is None
    assert note is not None
    assert outcome.replace("_", " ") in note
    none_injected = _summary(faults=[])
    assert decide(none_injected) == (None, "no verdict: nothing was injected")


# --- the alert book ------------------------------------------------------------------------


def test_alert_book_records_transitions_and_ignores_no_data() -> None:
    events: list[Event] = []
    alerts: list[AlertSummary] = []
    book = AlertBook("classic", alerts, events.append, lambda now: 1.5)
    book.update("B1-health", "t", None)
    book.update("B1-health", "t", False)
    assert alerts == []
    book.update("B1-health", "t", True)
    book.update("B1-health", "t", True)  # still the same alert
    book.update("B1-health", "t", None)  # no data keeps it open
    assert len(alerts) == 1
    assert alerts[0].cleared_at is None
    assert alerts[0].ttd_s == 1.5
    book.update("B1-health", "t", False)
    assert alerts[0].cleared_at is not None
    book.update("B1-health", "t", True)  # a new firing is a new alert
    assert len(alerts) == 2
    assert [type(e) for e in events] == [AlertFired, AlertCleared, AlertFired]
    assert all(e.source == "classic" for e in events if isinstance(e, AlertFired))


# --- B1 and B2 -----------------------------------------------------------------------------


class FakeProm:
    """Answers instant queries from ``values``; a value may be a function, or 'many' for a
    two-series result."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.queries: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        query = request.url.params["query"]
        self.queries.append(query)
        value = self.values.get(query)
        if callable(value):
            value = value()
        if value == "many":
            result = [{"metric": {"i": str(i)}, "value": [0, "1"]} for i in range(2)]
        elif value is None:
            result = []
        else:
            result = [{"metric": {}, "value": [0, str(value)]}]
        data = {"resultType": "vector", "result": result}
        return httpx.Response(200, json={"status": "success", "data": data})

    def client(self) -> PrometheusClient:
        return PrometheusClient("http://prom.test", transport=httpx.MockTransport(self.handle))


def _monitor(
    health: Callable[[], bool], prom: FakeProm | None, proxy: str | None = "http://proxy"
) -> tuple[ClassicMonitor, list[AlertSummary]]:
    alerts: list[AlertSummary] = []

    async def check(url: str) -> bool:
        assert url == "http://engine/health"
        return health()

    book = AlertBook("classic", alerts, lambda e: None, lambda now: None)
    client = prom.client() if prom is not None else None
    return ClassicMonitor("http://engine/health", check, client, proxy, book), alerts


async def test_b1_fires_on_the_third_failure_in_a_row_and_one_success_clears() -> None:
    answers = iter([False, False, True, False, False, False, True])
    monitor, alerts = _monitor(lambda: next(answers), None)
    for _ in range(5):
        await monitor.poll()
    assert alerts == []  # 2 failures, a success, then 2 more: no streak of 3
    await monitor.poll()
    assert [a.detector for a in alerts] == [B1_HEALTH]
    assert alerts[0].target == "http://engine/health"
    await monitor.poll()
    assert alerts[0].cleared_at is not None
    assert not monitor.b2  # no Prometheus: B2 is off


async def test_b2_error_rate_and_latency_rules() -> None:
    prom = FakeProm()
    prom.values[p99_query("300s")] = 0.2
    rate = {"value": 0.01}
    p99 = {"value": 0.3}
    prom.values[ERROR_RATE_QUERY] = lambda: rate["value"]
    prom.values[p99_query()] = lambda: p99["value"]
    monitor, alerts = _monitor(lambda: True, prom)
    assert await monitor.capture_steady_p99(300) == 0.2
    await monitor.poll()
    assert alerts == []  # 1 % errors, 0.3 s < 2 * 0.2 s
    rate["value"] = 0.06
    p99["value"] = 0.41
    await monitor.poll()
    assert [a.detector for a in alerts] == [B2_ERROR_RATE, B2_P99_LATENCY]
    assert {a.target for a in alerts} == {"http://proxy"}
    rate["value"] = None  # no traffic: no data keeps the alert as it was
    await monitor.poll()
    assert alerts[0].cleared_at is None
    rate["value"] = 0.0
    p99["value"] = 0.39
    await monitor.poll()
    assert all(a.cleared_at is not None for a in alerts)


async def test_b2_latency_is_off_without_a_steady_state_p99() -> None:
    prom = FakeProm()
    prom.values[p99_query()] = 99.0
    monitor, alerts = _monitor(lambda: True, prom)
    assert await monitor.capture_steady_p99(0.4) is None
    assert prom.queries == [p99_query("1s")]  # a sub-second steady state reads 1 s
    await monitor.poll()
    assert alerts == []
    assert p99_query() not in prom.queries


async def test_b2_treats_query_errors_as_no_data_and_needs_a_proxy() -> None:
    prom = FakeProm()
    prom.values[p99_query("60s")] = 0.1
    prom.values[ERROR_RATE_QUERY] = "many"  # not one series: PrometheusError, no data
    prom.values[p99_query()] = 1.0
    monitor, alerts = _monitor(lambda: True, prom)
    await monitor.capture_steady_p99(60)
    await monitor.poll()
    assert [a.detector for a in alerts] == [B2_P99_LATENCY]
    no_proxy, none = _monitor(lambda: True, FakeProm(), proxy=None)
    assert not no_proxy.b2
    await no_proxy.poll()
    assert none == []


# --- the health check and the events ---------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "healthy"),
    [(200, True), (204, True), (503, False), ("timeout", False), ("refused", False)],
)
async def test_check_health(answer: int | str, healthy: bool) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/health"
        if answer == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if answer == "refused":
            raise httpx.ConnectError("refused", request=request)
        assert isinstance(answer, int)
        return httpx.Response(answer)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        assert await check_health("http://engine/health", client=client) is healthy


def test_alert_events_from_before_lc024_still_parse() -> None:
    adapter: TypeAdapter[Any] = TypeAdapter(Event)
    old = adapter.validate_python(
        {"type": "AlertFired", "ts": "2026-12-17T00:00:00Z", "detector": "d", "target": "t"}
    )
    assert isinstance(old, AlertFired)
    assert old.source == "canary"
    assert isinstance(adapter.validate_python({"type": "PhaseChanged", "phase": "X"}), PhaseChanged)
