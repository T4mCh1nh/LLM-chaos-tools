"""State file: original host values, saved *before* a fault changes them.

Faults that change host state (``gpu.throttle`` clocks and power limit, ``infra.network``
qdiscs, ``infra.process_pause`` PIDs) save the original values here first. After an injector
crash, its start-up code reads the leftover entries and restores them (FR-25).

Rules:

- Writes are atomic: a temporary file in the same directory, fsync, then ``os.replace``.
  A crash leaves either the old file or the new one, never a half-written file.
- ``save`` never overwrites an entry. Re-applying a fault after a crash would otherwise
  replace the true original with already-faulted values.
- A corrupt file, or one with an unknown version, raises :class:`StateFileError`. It is never
  treated as empty, because that would silently lose the values recovery needs.

One process owns a state file; it is not safe for concurrent writers.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from datetime import UTC, datetime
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

from llm_chaos.safety.errors import StateFileError

__all__ = ["STATE_FILE_VERSION", "StateEntry", "StateFile"]

STATE_FILE_VERSION: Final = 1


class StateEntry(BaseModel):
    """The original values of what one fault changes.

    Attributes:
        fault_id: The FCP fault id.
        fault_type: The fault type, such as ``gpu.throttle``.
        saved_at: When the values were saved; stored in UTC.
        original: The executor's own Pydantic model, dumped with ``model_dump(mode="json")``.
    """

    model_config = ConfigDict(
        frozen=True, extra="forbid", alias_generator=to_camel, populate_by_name=True
    )

    fault_id: str = Field(min_length=1)
    fault_type: str = Field(min_length=1)
    saved_at: AwareDatetime
    original: dict[str, JsonValue]

    @field_validator("saved_at")
    @classmethod
    def _to_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class _StateDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    entries: dict[str, StateEntry]


class StateFile:
    """A JSON file of :class:`StateEntry` objects keyed by fault id.

    Args:
        path: The file. A missing file holds no entries; parent directories are created on
            the first save.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        """The state file."""
        return self._path

    def save(self, entry: StateEntry) -> None:
        """Persist the original values of a fault. Call it before changing anything.

        Raises:
            StateFileError: If the fault already has an entry, or the file is corrupt or
                cannot be written.
        """
        entries = self._load()
        if entry.fault_id in entries:
            raise StateFileError(
                f"fault {entry.fault_id!r} already has saved state in {self._path}; "
                "recover it and remove the entry before saving again"
            )
        entries[entry.fault_id] = entry
        self._write(entries)

    def get(self, fault_id: str) -> StateEntry | None:
        """Return the saved state of a fault, or None.

        Raises:
            StateFileError: If the file is corrupt.
        """
        return self._load().get(fault_id)

    def entries(self) -> list[StateEntry]:
        """Return every saved entry, oldest first: what start-up recovery must restore.

        Raises:
            StateFileError: If the file is corrupt.
        """
        return sorted(self._load().values(), key=lambda e: (e.saved_at, e.fault_id))

    def remove(self, fault_id: str) -> bool:
        """Drop a fault's entry after its recovery succeeded. Idempotent.

        Returns:
            True if an entry was removed, False if there was none.

        Raises:
            StateFileError: If the file is corrupt or cannot be written.
        """
        entries = self._load()
        if entries.pop(fault_id, None) is None:
            return False
        self._write(entries)
        return True

    def _load(self) -> dict[str, StateEntry]:
        try:
            raw = self._path.read_bytes()
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise StateFileError(f"cannot read {self._path}: {exc}") from exc
        try:
            document = _StateDocument.model_validate_json(raw)
        except ValidationError as exc:
            raise StateFileError(
                f"{self._path} is corrupt or not version {STATE_FILE_VERSION}. Do not delete "
                f"it: restore the values it holds by hand, then move it away. {exc}"
            ) from exc
        for key, entry in document.entries.items():
            if key != entry.fault_id:
                raise StateFileError(
                    f"{self._path}: entry key {key!r} does not match faultId {entry.fault_id!r}"
                )
        return dict(document.entries)

    def _write(self, entries: dict[str, StateEntry]) -> None:
        document = _StateDocument(version=STATE_FILE_VERSION, entries=dict(sorted(entries.items())))
        data = (document.model_dump_json(by_alias=True, indent=2) + "\n").encode("utf-8")
        directory = self._path.parent
        try:
            directory.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                prefix=f".{self._path.name}.", suffix=".tmp", dir=directory
            )
            tmp = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                tmp.replace(self._path)
            except BaseException:
                with contextlib.suppress(OSError):
                    tmp.unlink()
                raise
            _fsync_directory(directory)
        except OSError as exc:
            raise StateFileError(f"cannot write {self._path}: {exc}") from exc


def _fsync_directory(directory: Path) -> None:
    """Make the rename durable. POSIX only: Windows cannot open a directory for fsync."""
    if os.name != "posix":
        return
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
