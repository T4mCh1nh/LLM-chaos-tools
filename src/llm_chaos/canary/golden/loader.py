"""Load a probe set (JSONL) and its ``.meta.json`` sidecar, and check it fits the target."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

from llm_chaos.canary.errors import ProbeSetError
from llm_chaos.canary.golden.records import EchoChecksumRecord, GoldenExactRecord, ProbeRecord
from llm_chaos.spec import ProbeKind

__all__ = ["ProbeSet", "ProbeSetMeta", "check_target", "load_probe_set", "meta_path"]

_RUNNABLE: dict[ProbeKind, type[GoldenExactRecord] | type[EchoChecksumRecord]] = {
    ProbeKind.GOLDEN_EXACT: GoldenExactRecord,
    ProbeKind.ECHO_CHECKSUM: EchoChecksumRecord,
}
_LATER = {
    ProbeKind.LOGPROB_FINGERPRINT: "LC-020",
    ProbeKind.PREFIX_DIFFERENTIAL: "LC-034",
    ProbeKind.CROSS_REPLICA: "LC-046",
}
_OBJECT = TypeAdapter(dict[str, Any])


class ProbeSetMeta(BaseModel):
    """The ``<set>.meta.json`` sidecar, written by the golden-set builder.

    Only ``model`` is checked against the target today. TODO(LC-018): pin the full schema
    (engine, engineVersion, dtype, kvCacheDtype, tp, createdAt, calibration) and check engine
    version and dtype too (FR-39).
    """

    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="allow", frozen=True
    )

    model: str
    engine: str | None = None
    engine_version: str | None = None
    dtype: str | None = None


class ProbeSet(BaseModel):
    """The records of one kind from one probe-set file.

    Attributes:
        path: The JSONL file.
        kind: Which records were selected.
        records: The records of that kind, in file order.
        meta: The sidecar, or None when the set has none (hand-written ``.example`` sets).
    """

    model_config = ConfigDict(frozen=True)

    path: Path
    kind: ProbeKind
    records: list[ProbeRecord]
    meta: ProbeSetMeta | None = None

    @property
    def label(self) -> str:
        """``<file stem>/<kind>``: the ``probe_set`` label of results and metrics."""
        return f"{self.path.name.removesuffix('.jsonl')}/{self.kind.value}"


def meta_path(path: Path) -> Path:
    """``golden-v1.jsonl`` → ``golden-v1.meta.json``."""
    return path.with_name(path.name.removesuffix(".jsonl") + ".meta.json")


def load_probe_set(path: Path, kind: ProbeKind) -> ProbeSet:
    """Read ``path`` and keep its records of kind ``kind``.

    Every line must be a JSON object with a unique ``id`` and a known ``kind``. Only the
    records of ``kind`` are validated in full, so one file can hold kinds that later cards
    run.

    Raises:
        ProbeSetError: The file cannot be read, a line is invalid (the message lists every
            problem as ``file:line: field: message``), ``kind`` cannot run yet, or the file
            has no record of ``kind``.
    """
    if kind in _LATER:
        raise ProbeSetError(f"probe kind {kind.value} is not supported yet ({_LATER[kind]})")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ProbeSetError(f"{path}: cannot read the probe set: {exc}") from exc
    problems: list[str] = []
    seen: set[str] = set()
    records: list[ProbeRecord] = []
    model = _RUNNABLE[kind]
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        where = f"{path}:{number}"
        try:
            raw = _OBJECT.validate_python(json.loads(line))
        except (json.JSONDecodeError, ValidationError):
            problems.append(f"{where}: not a JSON object")
            continue
        record_id, record_kind = raw.get("id"), raw.get("kind")
        if not isinstance(record_id, str) or not record_id:
            problems.append(f"{where}: id: missing or not a string")
        elif record_id in seen:
            problems.append(f"{where}: id: duplicate {record_id!r}")
        else:
            seen.add(record_id)
        if record_kind not in {k.value for k in ProbeKind}:
            problems.append(f"{where}: kind: unknown {record_kind!r}")
            continue
        if record_kind != kind.value:
            continue
        try:
            records.append(model.model_validate(raw))
        except ValidationError as exc:
            problems.extend(f"{where}: {_field(e['loc'])}: {e['msg']}" for e in exc.errors())
    if problems:
        raise ProbeSetError("invalid probe set:\n" + "\n".join(problems))
    if not records:
        raise ProbeSetError(f"{path}: no record of kind {kind.value}")
    return ProbeSet(path=path, kind=kind, records=records, meta=_load_meta(meta_path(path)))


def check_target(probe_set: ProbeSet, model: str) -> None:
    """Refuse to run ``probe_set`` against a target that serves another model (FR-39).

    Raises:
        ProbeSetError: The meta file names another model.
    """
    meta = probe_set.meta
    if meta is not None and meta.model != model:
        raise ProbeSetError(
            f"{probe_set.path}: built for model {meta.model!r}, the target serves {model!r}"
        )


def _load_meta(path: Path) -> ProbeSetMeta | None:
    if not path.exists():
        return None
    try:
        return ProbeSetMeta.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise ProbeSetError(f"{path}: invalid meta file: {exc}") from exc


def _field(loc: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in loc) or "(record)"
