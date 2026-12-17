"""Orchestrator building blocks: conditions, timeline, targets, run directory (LC-014)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from llm_chaos.observability.events import PhaseChanged, read_events
from llm_chaos.orchestrator import TargetsFile, UnsupportedSpecError
from llm_chaos.orchestrator.conditions import ConditionTracker, compare
from llm_chaos.orchestrator.rundir import RunDirectory, run_id_for
from llm_chaos.orchestrator.summary import RunSummary
from llm_chaos.orchestrator.targets import check_supported, guard_targets, injector_endpoints
from llm_chaos.orchestrator.timeline import fault_seed, observe_end, plan_faults
from llm_chaos.safety import GuardRefusedError, LabGuard
from llm_chaos.spec import Condition, Experiment, parse_experiment

LATENCY = {
    "name": "slow",
    "type": "api.latency",
    "injector": "proxy",
    "start": "10s",
    "duration": "30s",
    "ttl": "60s",
    "params": {"delay": "100ms"},
}


def _exp(**spec: Any) -> Experiment:
    base: dict[str, Any] = {
        "seed": 7,
        "targets": {
            "engine": {"baseUrl": "http://localhost:8000", "model": "m"},
            "proxy": {"baseUrl": "http://localhost:8080", "control": "http://localhost:9401"},
            "prometheus": {"url": "http://localhost:9090"},
        },
        "steadyState": {
            "hypotheses": [{"name": "h", "promql": "up", "op": "==", "value": 1}],
        },
        "faults": [LATENCY],
    }
    base.update(spec)
    return parse_experiment(
        {
            "apiVersion": "llmchaos.dev/v1alpha1",
            "kind": "Experiment",
            "metadata": {"name": "unit"},
            "spec": base,
        }
    )


def _cond(op: str = ">=", value: float = 0.9, **extra: Any) -> Condition:
    return Condition.model_validate(
        {"name": "c", "canary": "pass_ratio", "op": op, "value": value, **extra}
    )


@pytest.mark.parametrize(
    ("op", "value", "bound", "expected"),
    [
        ("<", 1, 2, True),
        ("<=", 2, 2, True),
        (">", 2, 2, False),
        (">=", 2, 2, True),
        ("==", 1, 1, True),
        ("!=", 1, 1, False),
    ],
)
def test_compare(op: str, value: float, bound: float, expected: bool) -> None:
    assert compare(op, value, bound) is expected


def test_hypothesis_window_skips_no_data_and_needs_some() -> None:
    tracker = ConditionTracker(_cond())
    tracker.observe(None, 0.0)
    assert not tracker.window_holds(0.0)  # no data at all is not a pass
    tracker.observe(1.0, 1.0)
    tracker.observe(None, 2.0)  # skipped
    tracker.observe(0.95, 3.0)
    assert tracker.window_holds(3.0)
    assert tracker.last == 0.95
    tracker.observe(0.5, 4.0)
    tracker.observe(1.0, 5.0)
    assert not tracker.window_holds(5.0)  # one false evaluation breaks the window


def test_hypothesis_with_for_needs_the_last_for() -> None:
    tracker = ConditionTracker(_cond(**{"for": "10s"}))
    tracker.observe(0.1, 0.0)
    tracker.observe(1.0, 5.0)
    assert not tracker.window_holds(14.0)
    assert tracker.window_holds(15.0)  # held since t=5 for 10 s, the early failure is forgotten


def test_holds_now_for_abort_and_verify() -> None:
    abort = ConditionTracker(_cond("<", 0.5))
    abort.observe(None, 0.0)
    assert not abort.holds_now(0.0)  # never fires without data
    abort.observe(0.2, 1.0)
    assert abort.holds_now(1.0)
    abort.observe(None, 2.0)
    assert not abort.holds_now(2.0)  # without `for`, the last evaluation must have data
    held = ConditionTracker(_cond("<", 0.5, **{"for": "2s"}))
    held.observe(0.2, 0.0)
    held.observe(None, 1.0)  # a gap does not break the streak
    assert not held.holds_now(1.0)
    assert held.holds_now(2.0)
    held.observe(0.9, 3.0)
    assert not held.holds_now(3.0)


def test_timeline_ids_offsets_and_seeds() -> None:
    exp = _exp(
        faults=[
            LATENCY,
            {**LATENCY, "name": "err", "type": "api.error", "start": "5s", "params": {}},
            {**LATENCY, "name": "instant", "start": "50s", "duration": None},
        ]
    )
    planned = plan_faults(exp, "20261217T000000Z")
    assert [p.fault_id for p in planned] == [
        "unit/slow/20261217T000000Z",
        "unit/err/20261217T000000Z",
        "unit/instant/20261217T000000Z",
    ]
    assert [(p.start_s, p.end_s) for p in planned] == [(10, 40), (5, 35), (50, None)]
    assert observe_end(planned) == 50
    assert planned[0].url == "http://localhost:9401"
    assert planned[0].seed == fault_seed(7, "slow")
    assert len({p.seed for p in planned}) == 3
    assert fault_seed(7, "slow") == fault_seed(7, "slow") < 2**63
    request = planned[0].request("unit")
    assert request.seed == planned[0].seed
    assert request.experiment == "unit"
    assert request.params == planned[0].step.params


def test_v1_refuses_what_later_cards_bring() -> None:
    exp = _exp(
        targets={
            "engine": {
                "baseUrl": "http://localhost:8000",
                "model": "m",
                "control": ["http://localhost:9410"],
            },
            "proxy": {"baseUrl": "http://localhost:8080", "control": "http://localhost:9401"},
            "prometheus": {"url": "http://localhost:9090"},
        },
        faults=[
            LATENCY,
            {
                "name": "flip",
                "type": "model.weight_bitflip",
                "injector": "engine",
                "start": "0s",
                "ttl": "60s",
                "params": {"parameter": "w"},
            },
        ],
        recovery={"actions": ["reset_prefix_cache", "restart_engine"]},
    )
    with pytest.raises(UnsupportedSpecError) as info:
        check_supported(exp)
    message = str(info.value)
    for needle in ("LC-030", "LC-033", "restart_engine"):
        assert needle in message


def test_guard_checks_every_host() -> None:
    exp = _exp()
    hosts = "localhost"
    guard_targets(exp, LabGuard({"LLMCHAOS_LAB_MODE": "1", "LLMCHAOS_ALLOWED_TARGETS": hosts}))
    with pytest.raises(GuardRefusedError):
        guard_targets(exp, LabGuard({"LLMCHAOS_LAB_MODE": "1", "LLMCHAOS_ALLOWED_TARGETS": "x"}))
    endpoints = injector_endpoints(exp)
    assert [(e.name, e.url) for e in endpoints] == [("proxy", "http://localhost:9401")]


def test_run_directory_layout_and_collisions(tmp_path: Path) -> None:
    now = datetime(2026, 12, 17, 10, 15, 0, tzinfo=UTC)
    run_id = run_id_for(now)
    assert run_id == "20261217T101500Z"
    first = RunDirectory(tmp_path / "runs", "unit", run_id)
    second = RunDirectory(tmp_path / "runs", "unit", run_id)
    assert first.path.name == "20261217T101500Z_unit"
    assert second.path.name == "20261217T101500Z_unit-2"
    first.write_spec(_exp())
    first.write_targets(TargetsFile(experiment="unit", run_id=run_id, injectors=[]))
    first.emit(PhaseChanged(phase="PRECHECK"))
    first.write_summary(RunSummary(experiment="unit", run_id=run_id, seed=7, started_at=now))
    first.close()
    first.close()  # idempotent
    second.close()
    assert [e.phase for e in read_events(first.path / "events.jsonl")] == ["PRECHECK"]  # type: ignore[union-attr]
    summary = json.loads((first.path / "summary.json").read_text("utf-8"))
    assert summary["runId"] == run_id
    assert summary["verdict"] is None
    assert summary["verdictNote"] is None
    assert summary["classicAlerts"] == []
    assert json.loads((first.path / "targets.json").read_text("utf-8"))["runId"] == run_id
    with pytest.raises(ValueError, match="closed"):
        first.emit(PhaseChanged(phase="DONE"))
