"""State file (LC-013): original values survive a crash and are never overwritten."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from llm_chaos.safety.errors import StateFileError
from llm_chaos.safety.state_file import STATE_FILE_VERSION, StateEntry, StateFile

T0 = datetime(2027, 2, 1, 10, 31, tzinfo=UTC)

THROTTLE = StateEntry(
    fault_id="throttle/gpu0/1",
    fault_type="gpu.throttle",
    saved_at=T0,
    original={"gpu": 0, "powerLimitWatts": 250.5, "clocks": {"min": 210, "max": 1980}},
)
NETWORK = StateEntry(
    fault_id="net/eth0/1",
    fault_type="infra.network",
    saved_at=T0 + timedelta(seconds=5),
    original={"iface": "eth0", "qdisc": "noqueue", "handles": [], "note": None, "ok": True},
)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "state" / "node-agent.json"


def test_round_trip_through_a_new_instance(path: Path) -> None:
    StateFile(path).save(THROTTLE)
    StateFile(path).save(NETWORK)

    reopened = StateFile(path)  # what the agent sees after a crash and restart

    assert reopened.path == path
    assert reopened.get("throttle/gpu0/1") == THROTTLE
    assert reopened.get("net/eth0/1") == NETWORK
    assert reopened.entries() == [THROTTLE, NETWORK]


def test_file_format_is_versioned_camelcase_json(path: Path) -> None:
    StateFile(path).save(THROTTLE)

    document = json.loads(path.read_text(encoding="utf-8"))

    assert document["version"] == STATE_FILE_VERSION == 1
    entry = document["entries"]["throttle/gpu0/1"]
    assert entry["faultType"] == "gpu.throttle"
    assert entry["savedAt"] == "2027-02-01T10:31:00Z"
    assert entry["original"]["powerLimitWatts"] == 250.5


def test_saved_at_is_stored_in_utc() -> None:
    hanoi = timezone(timedelta(hours=7))

    entry = StateEntry(
        fault_id="f",
        fault_type="gpu.throttle",
        saved_at=datetime(2027, 2, 1, 17, 31, tzinfo=hanoi),
        original={},
    )

    assert entry.saved_at == T0
    assert entry.saved_at.tzinfo is UTC


def test_missing_file_holds_nothing(path: Path) -> None:
    state = StateFile(path)

    assert state.entries() == []
    assert state.get("anything") is None
    assert state.remove("anything") is False
    assert not path.exists()


def test_save_never_overwrites_the_original(path: Path) -> None:
    state = StateFile(path)
    state.save(THROTTLE)
    faulted = THROTTLE.model_copy(update={"original": {"gpu": 0, "powerLimitWatts": 100.0}})

    with pytest.raises(StateFileError, match="already has saved state"):
        state.save(faulted)

    assert state.get("throttle/gpu0/1") == THROTTLE


def test_remove_is_idempotent(path: Path) -> None:
    state = StateFile(path)
    state.save(THROTTLE)
    state.save(NETWORK)

    assert state.remove("throttle/gpu0/1") is True
    assert state.remove("throttle/gpu0/1") is False
    assert StateFile(path).entries() == [NETWORK]
    assert state.remove("net/eth0/1") is True
    assert StateFile(path).entries() == []


def test_writes_leave_no_temporary_files(path: Path) -> None:
    state = StateFile(path)
    state.save(THROTTLE)
    state.save(NETWORK)
    state.remove("net/eth0/1")

    assert sorted(p.name for p in path.parent.iterdir()) == [path.name]


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        "",
        '{"version": 2, "entries": {}}',
        '{"entries": {}}',
        '{"version": 1, "entries": {}, "extra": 1}',
    ],
)
def test_corrupt_or_unknown_file_is_an_error_not_empty(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    state = StateFile(path)

    with pytest.raises(StateFileError, match="Do not delete"):
        state.entries()
    with pytest.raises(StateFileError):
        state.save(NETWORK)
    assert path.read_text(encoding="utf-8") == content


def test_entry_key_must_match_its_fault_id(path: Path) -> None:
    path.parent.mkdir(parents=True)
    entry = THROTTLE.model_dump(mode="json", by_alias=True)
    path.write_text(json.dumps({"version": 1, "entries": {"other": entry}}), encoding="utf-8")

    with pytest.raises(StateFileError, match="does not match"):
        StateFile(path).entries()


def test_unreadable_file_is_an_error(path: Path) -> None:
    path.mkdir(parents=True)  # a directory where the file should be

    with pytest.raises(StateFileError, match="cannot read"):
        StateFile(path).entries()


def test_failed_write_keeps_the_old_file_and_no_temp(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = StateFile(path)
    state.save(THROTTLE)
    before = path.read_bytes()

    def crash(self: Path, target: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", crash)
    with pytest.raises(StateFileError, match="cannot write"):
        state.save(NETWORK)
    monkeypatch.undo()

    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == [path.name]
