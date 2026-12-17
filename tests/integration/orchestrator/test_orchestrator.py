"""Orchestrator v1 end to end: fake engine, real proxy and its FCP admin, in-process (LC-014)."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from datetime import timedelta

import pytest
import yaml

from llm_chaos.orchestrator import PrecheckError, UnsupportedSpecError
from llm_chaos.orchestrator.baselines import B1_HEALTH, B2_P99_LATENCY, p99_query
from llm_chaos.orchestrator.verdict import NO_ALERT_NOTE, SILENT_NOTE
from llm_chaos.safety import GuardRefusedError, LabGuard, read_audit_log
from llm_chaos.spec import Experiment

from .conftest import Lab, read_jsonl

FAULTS = "/v1/faults"


async def wait_for(condition: Callable[[], bool], limit: float = 10.0) -> None:
    deadline = time.monotonic() + limit
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met before the deadline")
        await asyncio.sleep(0.02)


def phases(path_events: list[dict[str, object]]) -> list[object]:
    return [e["phase"] for e in path_events if e["type"] == "PhaseChanged"]


async def test_happy_path_runs_every_phase_and_leaves_a_complete_run_directory(lab: Lab) -> None:
    result = await lab.orchestrator.run(lab.experiment())
    summary = result.summary
    assert summary.outcome == "completed"
    # No alert fired: the verdict needs the harm measurement.
    assert summary.verdict is None
    assert summary.verdict_note == NO_ALERT_NOTE
    assert summary.classic_alerts == []
    assert summary.canary_alerts == []
    assert summary.steady_state_p99_s is None  # the fake Prometheus has no data
    events = read_jsonl(result.path / "events.jsonl")
    assert phases(events) == [
        "PRECHECK",
        "STEADY_STATE",
        "INJECT",
        "OBSERVE",
        "RECOVER",
        "VERIFY",
        "REPORT",
        "DONE",
    ]
    types = [e["type"] for e in events]
    assert types.index("FaultInjected") < types.index("FaultRecovered")
    # The fault went through FCP and is gone from the proxy.
    assert lab.router.calls("POST", "admin.test", FAULTS) == 1
    assert lab.router.calls("DELETE", "admin.test", FAULTS) == 1
    assert not lab.fault_active
    fault = summary.faults[0]
    assert fault.recovered
    assert fault.recovery_reason == "delete"
    assert fault.injected_at is not None
    assert fault.recovered_at is not None
    assert fault.fault_id == f"smoke-test/slow-gateway/{summary.run_id}"
    assert summary.verify is not None
    assert summary.verify.passed
    assert [c.holds for c in summary.conditions if c.phase == "STEADY_STATE"] == [True]
    # The run directory.
    files = {p.name for p in result.path.iterdir()}
    assert files == {
        "spec.resolved.yaml",
        "targets.json",
        "events.jsonl",
        "canary.jsonl",
        "summary.json",
    }
    resolved = yaml.safe_load((result.path / "spec.resolved.yaml").read_text("utf-8"))
    assert resolved["spec"]["seed"] == 42
    targets = json.loads((result.path / "targets.json").read_text("utf-8"))
    assert targets["injectors"] == [{"name": "proxy", "kind": "proxy", "url": "http://admin.test"}]
    probes = read_jsonl(result.path / "canary.jsonl")
    assert probes
    assert all(p["outcome"] == "pass" for p in probes)
    on_disk = json.loads((result.path / "summary.json").read_text("utf-8"))
    assert on_disk["outcome"] == "completed"
    assert on_disk["faults"][0]["recoveryReason"] == "delete"
    # The orchestrator audits what it did.
    actions = [
        (r.action, r.result) for r in read_audit_log(lab.audit) if r.component == "orchestrator"
    ]
    assert actions == [("inject", "ok"), ("recover", "ok")]


async def test_an_abort_condition_triggers_recover(lab: Lab) -> None:
    exp = lab.experiment(
        abort=[{"name": "content-broken", "canary": "pass_ratio", "op": "<", "value": 0.5}],
    )
    exp = exp.model_copy(
        update={
            "spec": exp.spec.model_copy(
                update={
                    "faults": [
                        exp.spec.faults[0].model_copy(
                            update={"duration": exp.spec.faults[0].ttl / 2}
                        )
                    ]
                }
            )
        }
    )

    async def corrupt_once_injected() -> None:
        await wait_for(lambda: lab.fault_active)
        lab.engine.mode = "corrupt"  # silent: HTTP 200, wrong content

    helper = asyncio.create_task(corrupt_once_injected())
    started = time.monotonic()
    result = await lab.orchestrator.run(exp)
    await helper
    summary = result.summary
    assert summary.outcome == "aborted"
    assert summary.verdict == "ABORTED"
    assert summary.abort_reason == "abort condition content-broken holds"
    assert time.monotonic() - started < 2.0  # long before the 2.5 s fault would have ended
    assert not lab.fault_active
    assert summary.faults[0].recovered
    assert summary.verify is None  # no VERIFY after an abort
    events = read_jsonl(result.path / "events.jsonl")
    assert phases(events) == [
        "PRECHECK",
        "STEADY_STATE",
        "INJECT",
        "OBSERVE",
        "RECOVER",
        "REPORT",
        "DONE",
    ]
    types = [e["type"] for e in events]
    assert types.index("RunAborted") < types.index("FaultRecovered")
    # The canary alert fired during the fault and has a time to detect.
    assert summary.canary_alerts
    assert summary.canary_alerts[0].detector == "golden-pass"
    assert summary.canary_alerts[0].ttd_s is not None


async def test_a_failed_steady_state_injects_nothing(lab: Lab) -> None:
    lab.engine.mode = "corrupt"
    result = await lab.orchestrator.run(lab.experiment())
    assert result.summary.outcome == "aborted"
    assert result.summary.abort_reason == "steady state not met: canary-healthy"
    assert lab.router.calls("POST", "admin.test", FAULTS) == 0
    assert lab.router.calls("DELETE", "admin.test", FAULTS) == 0
    assert "RECOVER" in phases(read_jsonl(result.path / "events.jsonl"))


async def test_a_promql_abort_condition(lab: Lab) -> None:
    query = "sum(rate(llmchaos_proxy_requests_total{code=~'5..'}[30s]))"
    exp = lab.experiment(
        abort=[{"name": "error-storm", "promql": query, "op": ">", "value": 0.5}],
    )
    lab.prometheus.values[query] = 3.0
    result = await lab.orchestrator.run(exp)
    assert result.summary.abort_reason == "abort condition error-storm holds"
    assert lab.prometheus.values  # the client really asked
    assert not lab.fault_active


async def test_a_controller_crash_is_covered_by_the_lease(lab: Lab) -> None:
    """The controller loses the injector after the inject: no heartbeat, no DELETE. The
    injector's dead-man switch recovers the fault when its lease ends."""
    exp = lab.experiment()
    step = exp.spec.faults[0].model_copy(update={"ttl": exp.spec.faults[0].duration * 2})
    exp = exp.model_copy(update={"spec": exp.spec.model_copy(update={"faults": [step]})})

    async def cut_network_once_injected() -> None:
        await wait_for(lambda: lab.fault_active)
        lab.router.down.add("admin.test")

    helper = asyncio.create_task(cut_network_once_injected())
    result = await lab.orchestrator.run(exp)
    await helper
    fault = result.summary.faults[0]
    assert not fault.recovered
    assert fault.error is not None
    assert lab.fault_active  # nobody recovered it yet
    await asyncio.sleep(0.7)  # past the 0.6 s lease
    await lab.proxy.admin.state.fcp.leases.reap()
    assert not lab.fault_active
    lab.router.down.clear()
    async with lab.admin() as admin:
        record = await admin.get_fault(fault.fault_id)
    assert record.state == "recovered"
    assert record.recovery_reason == "ttl"
    audit = [r for r in read_audit_log(lab.audit) if r.component == "orchestrator"]
    # Two DELETE attempts failed: at the fault's end, and again (best effort) in RECOVER.
    assert [(r.action, r.result) for r in audit] == [
        ("inject", "ok"),
        ("recover", "failed"),
        ("recover", "failed"),
    ]


async def test_cancelling_the_run_still_recovers(lab: Lab) -> None:
    exp = lab.experiment()
    step = exp.spec.faults[0].model_copy(update={"duration": exp.spec.faults[0].ttl})
    exp = exp.model_copy(update={"spec": exp.spec.model_copy(update={"faults": [step]})})
    task = asyncio.create_task(lab.orchestrator.run(exp))
    await wait_for(lambda: lab.fault_active)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not lab.fault_active
    (run_dir,) = lab.runs.glob("*_smoke-test")
    summary = json.loads((run_dir / "summary.json").read_text("utf-8"))
    assert summary["outcome"] == "aborted"
    assert summary["abortReason"] == "interrupted"
    assert summary["faults"][0]["recovered"] is True


async def test_dry_run_injects_nothing(make_lab: Callable[..., Lab]) -> None:
    lab = make_lab(dry_run=True)
    started = time.monotonic()
    result = await lab.orchestrator.run(lab.experiment())
    assert time.monotonic() - started < 1.0  # no steady state, no waiting
    assert result.summary.outcome == "dry_run"
    assert lab.router.calls("POST", "admin.test", FAULTS) == 0
    assert lab.router.calls("GET", "admin.test", "/v1/capabilities") == 1
    assert lab.router.calls("POST", "proxy.test", "/v1/") == 0  # no canary either
    events = read_jsonl(result.path / "events.jsonl")
    assert phases(events) == ["PRECHECK", "DONE"]
    planned = [e for e in events if e["type"] == "FaultInjected"]
    assert len(planned) == 1
    assert planned[0]["planned"] is True
    assert {p.name for p in result.path.iterdir()} == {
        "spec.resolved.yaml",
        "targets.json",
        "events.jsonl",
        "summary.json",
    }
    assert not lab.audit.exists()


async def test_precheck_refusals_inject_nothing(lab: Lab) -> None:
    with pytest.raises(UnsupportedSpecError, match="LC-030") as info:
        await lab.orchestrator.run(
            lab.experiment(
                faults=[
                    {
                        "name": "flip",
                        "type": "model.weight_bitflip",
                        "injector": "engine",
                        "start": "0s",
                        "ttl": "5s",
                        "params": {"parameter": "model.layers.0.mlp.down_proj.weight"},
                    }
                ],
                targets={
                    "engine": {
                        "baseUrl": "http://engine.test",
                        "model": "fake-model",
                        "control": ["http://engine.test:9410"],
                    },
                    "proxy": {"baseUrl": "http://proxy.test", "control": "http://admin.test"},
                },
            )
        )
    assert "LC-030" in str(info.value)
    lab.orchestrator.guard = LabGuard({"LLMCHAOS_LAB_MODE": "0"})
    with pytest.raises(GuardRefusedError):
        await lab.orchestrator.run(lab.experiment())
    lab.orchestrator.guard = LabGuard(
        {"LLMCHAOS_LAB_MODE": "1", "LLMCHAOS_ALLOWED_TARGETS": "engine.test,proxy.test,prom.test"}
    )
    with pytest.raises(GuardRefusedError, match=r"admin\.test"):
        await lab.orchestrator.run(lab.experiment())
    assert lab.router.calls("POST", "admin.test", FAULTS) == 0
    summaries = [json.loads(p.read_text("utf-8")) for p in lab.runs.glob("*/summary.json")]
    assert len(summaries) == 3
    assert {s["outcome"] for s in summaries} == {"precheck_failed"}


async def test_precheck_refuses_an_unreachable_injector(lab: Lab) -> None:
    lab.router.down.add("admin.test")
    with pytest.raises(PrecheckError, match="injector proxy"):
        await lab.orchestrator.run(lab.experiment())


# --- classic baselines and the verdict (LC-024) ------------------------------------------


def _longer_fault(exp: Experiment, duration_s: float) -> Experiment:
    step = exp.spec.faults[0].model_copy(update={"duration": timedelta(seconds=duration_s)})
    return exp.model_copy(update={"spec": exp.spec.model_copy(update={"faults": [step]})})


async def test_gateway_latency_gives_loud_detected(lab: Lab) -> None:
    lab.prometheus.values[p99_query("1s")] = 0.05  # the 0.4 s steady state rounds up to 1 s
    lab.prometheus.values[p99_query()] = lambda: 0.5 if lab.fault_active else 0.05
    result = await lab.orchestrator.run(lab.experiment())
    summary = result.summary
    assert summary.verdict == "LOUD_DETECTED"
    assert summary.verdict_note is None
    assert summary.steady_state_p99_s == 0.05
    (alert,) = summary.classic_alerts
    assert alert.detector == B2_P99_LATENCY
    assert alert.target == "http://proxy.test"
    assert alert.ttd_s is not None
    assert alert.ttd_s >= 0
    assert alert.cleared_at is not None  # back below 2x once the fault is gone
    events = read_jsonl(result.path / "events.jsonl")
    classic = [e for e in events if e["type"] == "AlertFired" and e["source"] == "classic"]
    assert [e["detector"] for e in classic] == [B2_P99_LATENCY]


async def test_a_dead_engine_gives_loud_detected_through_b1(lab: Lab) -> None:
    """The engine stops answering its health check during the fault (the proxy's own upstream
    connection is left alone, so only the classic check sees it)."""

    async def kill_engine_during_the_fault() -> None:
        await wait_for(lambda: lab.fault_active)
        lab.router.down.add("engine.test")
        await wait_for(lambda: not lab.fault_active)
        lab.router.down.clear()

    helper = asyncio.create_task(kill_engine_during_the_fault())
    result = await lab.orchestrator.run(_longer_fault(lab.experiment(), 0.5))
    await helper
    summary = result.summary
    assert summary.verdict == "LOUD_DETECTED"
    assert [a.detector for a in summary.classic_alerts] == [B1_HEALTH]
    assert summary.classic_alerts[0].target == "http://engine.test/health"
    assert summary.classic_alerts[0].cleared_at is not None


async def test_wrong_content_alone_gives_silent_detected(lab: Lab) -> None:
    async def corrupt_during_the_fault() -> None:
        await wait_for(lambda: lab.fault_active)
        lab.engine.mode = "corrupt"  # HTTP 200, normal latency, wrong answers
        await wait_for(lambda: not lab.fault_active)
        lab.engine.mode = "healthy"

    helper = asyncio.create_task(corrupt_during_the_fault())
    result = await lab.orchestrator.run(_longer_fault(lab.experiment(), 0.6))
    await helper
    summary = result.summary
    assert summary.outcome == "completed"
    assert summary.verdict == "SILENT_DETECTED"
    assert summary.verdict_note == SILENT_NOTE
    assert summary.classic_alerts == []
    assert [a.detector for a in summary.canary_alerts] == ["golden-pass"]
