"""Run events and their JSONL sink (LC-014)."""

from __future__ import annotations

import json
from pathlib import Path

from llm_chaos.observability.events import (
    AlertFired,
    ConditionResult,
    FaultInjected,
    FaultRecovered,
    JsonlEventSink,
    PhaseChanged,
    RunAborted,
    read_events,
)


def test_events_round_trip_as_camel_case_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    sink = JsonlEventSink(path)
    events = [
        PhaseChanged(phase="PRECHECK", dry_run=True),
        FaultInjected(name="f", fault_id="e/f/1", fault_type="api.latency", injector="proxy"),
        AlertFired(detector="golden-pass", target="proxy:8080"),
        ConditionResult(phase="STEADY_STATE", name="h", holds=True, value=1.0),
        FaultRecovered(
            name="f", fault_id="e/f/1", fault_type="api.latency", ok=True, reason="delete"
        ),
        RunAborted(phase="OBSERVE", reason="abort"),
    ]
    for event in events:
        sink.emit(event)
    sink.close()
    lines = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    assert lines[0]["dryRun"] is True
    assert lines[1]["faultId"] == "e/f/1"
    assert all(line["ts"].endswith("Z") or "+00:00" in line["ts"] for line in lines)
    assert read_events(path) == events
    JsonlEventSink(path).close()  # appending never truncates
    assert len(read_events(path)) == len(events)
