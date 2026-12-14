"""Append-only audit log: one JSON object per line for every inject, recover and panic.

The file (``runs/audit.jsonl`` by default) answers FR-24: who did what, when, with which
params and seed, and with what result. Every line is an :class:`AuditRecord` serialised with
camelCase keys, like FCP payloads. The schema is versioned by ``schemaVersion``; its JSON Schema
is ``AuditRecord.model_json_schema(by_alias=True)``.

Append-only by construction: the only write path opens the file with ``O_APPEND`` and writes
one whole line with a single ``write`` call. Nothing here seeks, truncates or rewrites.
"""

from __future__ import annotations

import getpass
import logging
import os
import socket
import threading
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationError,
    field_validator,
)
from pydantic.alias_generators import to_camel

from llm_chaos.safety.errors import AuditLogError

__all__ = [
    "AUDIT_SCHEMA_VERSION",
    "RUNS_DIR_ENV",
    "AuditAction",
    "AuditLog",
    "AuditRecord",
    "AuditResult",
    "default_actor",
    "default_audit_path",
    "read_audit_log",
]

logger = logging.getLogger(__name__)

AUDIT_SCHEMA_VERSION: Final = 1
RUNS_DIR_ENV: Final = "LLMCHAOS_RUNS_DIR"
_DEFAULT_RUNS_DIR: Final = "runs"
_AUDIT_FILE: Final = "audit.jsonl"

# O_BINARY stops Windows from turning "\n" into "\r\n"; it does not exist on POSIX.
_APPEND_FLAGS: Final[int] = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)


class AuditAction(StrEnum):
    """What was done."""

    INJECT = "inject"
    RECOVER = "recover"
    PANIC = "panic"


class AuditResult(StrEnum):
    """How it ended: the ``result`` label of ``llmchaos_fault_injections_total``.

    A guard refusal is ``inject`` with ``rejected``.
    """

    OK = "ok"
    REJECTED = "rejected"
    FAILED = "failed"


class AuditRecord(BaseModel):
    """One line of the audit log (schema version 1).

    Attributes:
        schema_version: Always 1 for this schema (JSON ``schemaVersion``).
        ts: When it happened, as a timezone-aware time; stored in UTC.
        actor: Who: ``user@host`` (see :func:`default_actor`) or a service identity.
        component: Which process: ``cli``, ``orchestrator``, ``proxy``, ``node-agent``,
            ``engine-plugin``.
        action: What was done.
        result: How it ended.
        fault_id: The FCP fault id, if the action concerns one fault.
        fault_type: The fault type, such as ``model.kv_bitflip``.
        target: The host, injector or endpoint acted on.
        experiment: The experiment name, if any.
        params: The fault params as sent.
        seed: The seed used, if any.
        reason: Why: the recovery reason (``delete``, ``ttl``, ``panic``) or the refusal reason.
        details: What the action produced, such as recovered fault ids.
        error: The error message when ``result`` is ``failed``.
    """

    model_config = ConfigDict(
        frozen=True, extra="forbid", alias_generator=to_camel, populate_by_name=True
    )

    schema_version: Literal[1] = AUDIT_SCHEMA_VERSION
    ts: AwareDatetime
    actor: str = Field(min_length=1)
    component: str = Field(min_length=1)
    action: AuditAction
    result: AuditResult
    fault_id: str | None = None
    fault_type: str | None = None
    target: str | None = None
    experiment: str | None = None
    params: dict[str, JsonValue] = Field(default_factory=dict)
    seed: int | None = None
    reason: str | None = None
    details: dict[str, JsonValue] = Field(default_factory=dict)
    error: str | None = None

    @field_validator("ts")
    @classmethod
    def _to_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    def to_json_line(self) -> str:
        """Serialise as one JSONL line (camelCase keys, newline-terminated)."""
        return self.model_dump_json(by_alias=True) + "\n"


def default_audit_path(environ: Mapping[str, str] | None = None) -> Path:
    """Return ``$LLMCHAOS_RUNS_DIR/audit.jsonl``, or ``runs/audit.jsonl`` if it is unset."""
    env = os.environ if environ is None else environ
    return Path(env.get(RUNS_DIR_ENV) or _DEFAULT_RUNS_DIR) / _AUDIT_FILE


def default_actor() -> str:
    """Return ``user@host`` for the current process, with ``unknown`` for a missing part."""
    try:
        user = getpass.getuser()
    except (OSError, KeyError, ImportError):  # no login name, e.g. in a minimal container
        user = "unknown"
    return f"{user}@{socket.gethostname() or 'unknown'}"


def read_audit_log(path: Path) -> Iterator[AuditRecord]:
    """Read and validate every record of an audit log, in file order.

    A missing file holds no records.

    Raises:
        AuditLogError: On the first line that is not a valid record, with its line number.
    """
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as lines:
        for number, line in enumerate(lines, start=1):
            try:
                yield AuditRecord.model_validate_json(line)
            except ValidationError as exc:
                raise AuditLogError(f"{path}:{number}: not a valid audit record: {exc}") from exc


class AuditLog:
    """Appends audit records to a JSONL file.

    Args:
        path: The log file. Its parent directories are created on the first append.
        fsync: Flush every record to disk before returning. Keep it on outside tests: the
            audit must survive the crash it may help to explain.
    """

    def __init__(self, path: Path, *, fsync: bool = True) -> None:
        self._path = path
        self._fsync = fsync
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        """The log file."""
        return self._path

    def append(self, record: AuditRecord) -> None:
        """Append one record as one line.

        Raises:
            AuditLogError: If the file cannot be written.
        """
        data = record.to_json_line().encode("utf-8")
        with self._lock:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(self._path, _APPEND_FLAGS, 0o644)
                try:
                    view = memoryview(data)
                    while view:
                        view = view[os.write(fd, view) :]
                    if self._fsync:
                        os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError as exc:
                logger.exception("cannot write the audit log", extra={"path": str(self._path)})
                raise AuditLogError(f"cannot append to {self._path}: {exc}") from exc

    def read(self) -> list[AuditRecord]:
        """Return every record in the log.

        Raises:
            AuditLogError: If a line is not a valid record.
        """
        return list(read_audit_log(self._path))
