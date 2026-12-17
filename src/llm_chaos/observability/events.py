"""Typed run events and the JSONL sink of ``<run>/events.jsonl`` (docs/03, "Run directory").

Every event has a ``type`` and a UTC ``ts``. The orchestrator emits them; LC-037 adds sinks
beyond the run file (Grafana annotations).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Annotated, Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, TypeAdapter
from pydantic.alias_generators import to_camel

__all__ = [
    "AlertCleared",
    "AlertFired",
    "ConditionResult",
    "Event",
    "EventSink",
    "FaultInjected",
    "FaultRecovered",
    "JsonlEventSink",
    "LoadSkipped",
    "PhaseChanged",
    "RunAborted",
    "read_events",
]


def _now() -> datetime:
    return datetime.now(UTC)


class _Event(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, frozen=True, extra="forbid"
    )

    ts: AwareDatetime = Field(default_factory=_now)


class PhaseChanged(_Event):
    """The run entered ``phase`` (PRECHECK, STEADY_STATE, INJECT, OBSERVE, RECOVER, VERIFY,
    REPORT, DONE)."""

    type: Literal["PhaseChanged"] = "PhaseChanged"
    phase: str
    dry_run: bool = False


class FaultInjected(_Event):
    """A fault became active on its injector, or would have (dry run)."""

    type: Literal["FaultInjected"] = "FaultInjected"
    name: str
    fault_id: str
    fault_type: str
    injector: str
    planned: bool = False
    details: dict[str, JsonValue] = Field(default_factory=dict)


class FaultRecovered(_Event):
    """A fault was recovered, or its recovery failed (``ok`` False, ``error`` set)."""

    type: Literal["FaultRecovered"] = "FaultRecovered"
    name: str
    fault_id: str
    fault_type: str
    ok: bool
    reason: str | None = None
    error: str | None = None


class AlertFired(_Event):
    """A detector started firing: a canary detector, or a classic baseline (B1, B2)."""

    type: Literal["AlertFired"] = "AlertFired"
    detector: str
    target: str
    source: Literal["canary", "classic"] = "canary"


class AlertCleared(_Event):
    """A detector stopped firing."""

    type: Literal["AlertCleared"] = "AlertCleared"
    detector: str
    target: str
    source: Literal["canary", "classic"] = "canary"


class ConditionResult(_Event):
    """The verdict on a steady-state hypothesis or an abort condition."""

    type: Literal["ConditionResult"] = "ConditionResult"
    phase: str
    name: str
    holds: bool
    value: float | None = None
    detail: str = ""


class LoadSkipped(_Event):
    """The spec asks for load that this version cannot generate yet."""

    type: Literal["LoadSkipped"] = "LoadSkipped"
    reason: str


class RunAborted(_Event):
    """The run stopped early; RECOVER still runs."""

    type: Literal["RunAborted"] = "RunAborted"
    phase: str
    reason: str


Event = Annotated[
    PhaseChanged
    | FaultInjected
    | FaultRecovered
    | AlertFired
    | AlertCleared
    | ConditionResult
    | LoadSkipped
    | RunAborted,
    Field(discriminator="type"),
]
"""Any run event, selected by ``type``."""

_EVENT = TypeAdapter[Event](Event)


class EventSink(Protocol):
    """Receives every event of a run."""

    def emit(self, event: Event) -> None:
        """Handle one event. Must not block for long: it is called from the event loop."""


class JsonlEventSink:
    """Appends events to a JSONL file, one line each, flushed per line.

    A line is a few hundred bytes into an already open buffered file, so writing it from the
    event loop does not stall it.

    Args:
        path: The file; created if missing, appended to otherwise.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._file: IO[str] | None = path.open("a", encoding="utf-8")

    def emit(self, event: Event) -> None:
        """Write ``event`` as one camelCase JSON line."""
        if self._file is None:
            raise ValueError("the event sink is closed")
        self._file.write(_EVENT.dump_json(event, by_alias=True).decode() + "\n")
        self._file.flush()

    def close(self) -> None:
        """Close the file. Idempotent."""
        if self._file is not None:
            self._file.close()
            self._file = None


def read_events(path: Path) -> list[Event]:
    """Read back an ``events.jsonl`` file."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [_EVENT.validate_json(line) for line in lines if line.strip()]
