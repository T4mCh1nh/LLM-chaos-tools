"""Audit log (LC-013): append-only JSONL with a versioned schema."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from llm_chaos.safety import audit
from llm_chaos.safety.audit import (
    AUDIT_SCHEMA_VERSION,
    RUNS_DIR_ENV,
    AuditAction,
    AuditLog,
    AuditRecord,
    AuditResult,
    default_actor,
    default_audit_path,
    read_audit_log,
)
from llm_chaos.safety.errors import AuditLogError

T0 = datetime(2027, 2, 1, 10, 31, tzinfo=UTC)


def _record(n: int = 0, **changes: object) -> AuditRecord:
    fields: dict[str, object] = {
        "ts": T0 + timedelta(seconds=n),
        "actor": "alice@lab-gpu",
        "component": "engine-plugin",
        "action": AuditAction.INJECT,
        "result": AuditResult.OK,
        "fault_id": f"kv-bitflip-silent/flip-kv/{n}",
        "fault_type": "model.kv_bitflip",
        "target": "http://127.0.0.1:9410",
        "experiment": "kv-bitflip-silent",
        "params": {"layers": [8, 9], "bit": "exponent_msb", "blocks": {"count": 4}},
        "seed": 7,
    }
    fields.update(changes)
    return AuditRecord.model_validate(fields)


# --- Schema ---


def test_record_serialises_one_camelcase_line_with_the_schema_version() -> None:
    line = _record().to_json_line()

    assert line.endswith("\n")
    assert line.count("\n") == 1
    data = json.loads(line)
    assert data["schemaVersion"] == AUDIT_SCHEMA_VERSION == 1
    assert data["faultId"] == "kv-bitflip-silent/flip-kv/0"
    assert data["faultType"] == "model.kv_bitflip"
    assert data["ts"] == "2027-02-01T10:31:00Z"
    assert data["params"]["blocks"] == {"count": 4}


def test_timestamps_are_stored_in_utc() -> None:
    hanoi = timezone(timedelta(hours=7))

    record = _record(ts=datetime(2027, 2, 1, 17, 31, tzinfo=hanoi))

    assert record.ts == T0
    assert record.ts.tzinfo is UTC


@pytest.mark.parametrize(
    "changes",
    [
        {"ts": datetime(2027, 2, 1, 10, 31)},  # naive time
        {"schemaVersion": 2},
        {"action": "delete_everything"},
        {"result": "maybe"},
        {"actor": ""},
        {"unexpected": "field"},
        {"params": {"not_json": object()}},
    ],
)
def test_schema_rejects_invalid_records(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _record(**changes)


def test_json_schema_lists_the_required_fields() -> None:
    schema = AuditRecord.model_json_schema(by_alias=True)

    assert set(schema["required"]) == {"ts", "actor", "component", "action", "result"}
    assert {"schemaVersion", "faultId", "faultType", "seed", "reason", "details", "error"} <= set(
        schema["properties"]
    )
    assert schema["additionalProperties"] is False


# --- Append-only file ---


def test_append_then_read_round_trips(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "runs" / "audit.jsonl")
    records = [
        _record(0),
        _record(1, action=AuditAction.RECOVER, reason="ttl", details={"restored": 8}),
        _record(2, result=AuditResult.REJECTED, reason="lab mode is off", params={}),
    ]

    for record in records:
        log.append(record)

    assert log.read() == records
    assert len(log.path.read_bytes().splitlines()) == 3


def test_appends_never_change_existing_bytes(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    first = AuditLog(path, fsync=False)
    first.append(_record(0))
    first.append(_record(1))
    before = path.read_bytes()

    AuditLog(path, fsync=False).append(_record(2))  # a new process appending later

    after = path.read_bytes()
    assert after.startswith(before)
    assert after[len(before) :] == _record(2).to_json_line().encode()
    assert b"\r\n" not in after


def test_concurrent_appends_keep_whole_lines(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl", fsync=False)

    def writer(offset: int) -> None:
        for n in range(25):
            log.append(_record(offset + n, details={"pad": "x" * 2000}))

    threads = [threading.Thread(target=writer, args=(i * 100,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    records = log.read()
    assert len(records) == 100
    assert len({r.fault_id for r in records}) == 100


def test_reading_a_missing_log_gives_no_records(tmp_path: Path) -> None:
    assert AuditLog(tmp_path / "none.jsonl").read() == []


def test_an_invalid_line_is_reported_with_its_number(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    path.write_text(_record(0).to_json_line() + '{"torn": \n', encoding="utf-8")

    with pytest.raises(AuditLogError, match=r"audit\.jsonl:2: not a valid audit record"):
        list(read_audit_log(path))


def test_write_failure_raises_audit_log_error(tmp_path: Path) -> None:
    directory = tmp_path / "audit.jsonl"
    directory.mkdir()  # a directory where the file should be

    with pytest.raises(AuditLogError, match="cannot append"):
        AuditLog(directory).append(_record())


# --- Defaults ---


def test_default_path_follows_the_runs_dir_setting() -> None:
    assert default_audit_path({RUNS_DIR_ENV: "/data/runs"}) == Path("/data/runs/audit.jsonl")
    assert default_audit_path({}) == Path("runs/audit.jsonl")
    assert default_audit_path({RUNS_DIR_ENV: ""}) == Path("runs/audit.jsonl")


def test_default_path_reads_os_environ(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(RUNS_DIR_ENV, str(tmp_path))

    assert default_audit_path() == tmp_path / "audit.jsonl"


def test_default_actor_is_user_at_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audit.getpass, "getuser", lambda: "alice")
    monkeypatch.setattr(audit.socket, "gethostname", lambda: "lab-gpu")

    assert default_actor() == "alice@lab-gpu"


def test_default_actor_survives_a_missing_login(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_login() -> str:
        raise OSError("no login name")

    monkeypatch.setattr(audit.getpass, "getuser", no_login)
    monkeypatch.setattr(audit.socket, "gethostname", lambda: "")

    assert default_actor() == "unknown@unknown"
