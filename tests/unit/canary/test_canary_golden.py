"""Probe-set records and loader (LC-019)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from llm_chaos.canary import ProbeSetError, load_probe_set
from llm_chaos.canary.golden import (
    EchoChecksumRecord,
    GoldenExactRecord,
    check_target,
    meta_path,
)
from llm_chaos.spec import ProbeKind

REPO = Path(__file__).resolve().parents[3]
EXAMPLE = REPO / "canary-sets" / "golden-v0.example.jsonl"

GOLDEN = {
    "id": "g1",
    "kind": "golden_exact",
    "messages": [{"role": "user", "content": "What is 1 + 2?"}],
    "expected": "3",
    "match": "exact_stripped",
    "maxTokens": 4,
}
ECHO = {"id": "e1", "kind": "echo_checksum", "template": "Repeat exactly: {nonce}"}


def _write(tmp_path: Path, *lines: Any, name: str = "set.jsonl") -> Path:
    path = tmp_path / name
    text = "\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines)
    path.write_text(text + "\n", encoding="utf-8")
    return path


def test_example_set_loads_both_runnable_kinds() -> None:
    golden = load_probe_set(EXAMPLE, ProbeKind.GOLDEN_EXACT)
    assert [r.id for r in golden.records][:2] == ["arith-0001", "arith-0002"]
    assert all(isinstance(r, GoldenExactRecord) for r in golden.records)
    assert golden.label == "golden-v0.example/golden_exact"
    assert golden.meta is None
    echo = load_probe_set(EXAMPLE, ProbeKind.ECHO_CHECKSUM)
    assert [r.id for r in echo.records] == ["echo-0001"]
    record = echo.records[0]
    assert isinstance(record, EchoChecksumRecord)
    assert record.nonce_length == 24
    assert record.nonce_alphabet == "base32"


@pytest.mark.parametrize(
    ("kind", "card"),
    [
        (ProbeKind.LOGPROB_FINGERPRINT, "LC-020"),
        (ProbeKind.PREFIX_DIFFERENTIAL, "LC-034"),
        (ProbeKind.CROSS_REPLICA, "LC-046"),
    ],
)
def test_later_kinds_are_refused_with_their_card(kind: ProbeKind, card: str) -> None:
    with pytest.raises(ProbeSetError, match=card):
        load_probe_set(EXAMPLE, kind)


def test_problems_are_listed_with_line_and_field(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        GOLDEN,
        "not json",
        "[1, 2]",
        {**GOLDEN},  # duplicate id
        {"id": "x", "kind": "golden_magic"},
        {**GOLDEN, "id": "g2", "matchh": "exact"},
        {**GOLDEN, "id": "g3", "maxTokens": 0},
        {"kind": "echo_checksum", "template": "{nonce}"},
    )
    with pytest.raises(ProbeSetError) as info:
        load_probe_set(path, ProbeKind.GOLDEN_EXACT)
    message = str(info.value)
    assert f"{path}:2: not a JSON object" in message
    assert f"{path}:3: not a JSON object" in message
    assert f"{path}:4: id: duplicate 'g1'" in message
    assert f"{path}:5: kind: unknown 'golden_magic'" in message
    assert f"{path}:6: matchh: Extra inputs are not permitted" in message
    assert f"{path}:7: maxTokens" in message
    assert f"{path}:8: id: missing" in message


def test_other_kinds_are_not_validated_in_full(tmp_path: Path) -> None:
    broken_echo = {"id": "e9", "kind": "echo_checksum", "template": "no placeholder"}
    probe_set = load_probe_set(_write(tmp_path, GOLDEN, broken_echo), ProbeKind.GOLDEN_EXACT)
    assert [r.id for r in probe_set.records] == ["g1"]


def test_blank_lines_are_skipped_and_an_empty_kind_is_an_error(tmp_path: Path) -> None:
    path = _write(tmp_path, GOLDEN, "", "   ")
    assert len(load_probe_set(path, ProbeKind.GOLDEN_EXACT).records) == 1
    with pytest.raises(ProbeSetError, match="no record of kind echo_checksum"):
        load_probe_set(path, ProbeKind.ECHO_CHECKSUM)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ProbeSetError, match="cannot read"):
        load_probe_set(tmp_path / "nope.jsonl", ProbeKind.GOLDEN_EXACT)


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"prompt": "What is 1 + 2?"}, "exactly one of messages, prompt"),
        ({"messages": None}, "exactly one of messages, prompt"),
        ({"match": "regex", "expected": "("}, "not a valid regex"),
        ({"match": "exact", "expected": {"a": 1}}, "needs a string expected"),
        ({"match": "numeric", "expected": "three"}, "needs a number"),
        ({"match": "numeric", "expected": True}, "needs a number"),
    ],
)
def test_golden_record_rules(change: dict[str, Any], error: str) -> None:
    with pytest.raises(ValidationError, match=error):
        GoldenExactRecord.model_validate({**GOLDEN, **change})


def test_golden_record_accepts_a_raw_prompt_and_numbers() -> None:
    record = GoldenExactRecord.model_validate(
        {**GOLDEN, "messages": None, "prompt": "1+2=", "match": "numeric", "expected": 3}
    )
    assert record.prompt == "1+2="


def test_echo_record_needs_one_placeholder() -> None:
    with pytest.raises(ValidationError, match="exactly once"):
        EchoChecksumRecord.model_validate({**ECHO, "template": "{nonce} {nonce}"})
    with pytest.raises(ValidationError):
        EchoChecksumRecord.model_validate({**ECHO, "nonceLength": 2})


def test_meta_sidecar_and_target_check(tmp_path: Path) -> None:
    path = _write(tmp_path, GOLDEN, name="golden-v1.jsonl")
    assert meta_path(path) == tmp_path / "golden-v1.meta.json"
    meta = {"model": "qwen", "engine": "vllm", "engineVersion": "0.35.0", "tp": 1}
    meta_path(path).write_text(json.dumps(meta), encoding="utf-8")
    probe_set = load_probe_set(path, ProbeKind.GOLDEN_EXACT)
    assert probe_set.meta is not None
    assert probe_set.meta.engine_version == "0.35.0"
    check_target(probe_set, "qwen")
    with pytest.raises(ProbeSetError, match="built for model 'qwen'"):
        check_target(probe_set, "llama")


def test_invalid_meta_sidecar(tmp_path: Path) -> None:
    path = _write(tmp_path, GOLDEN, name="g.jsonl")
    meta_path(path).write_text('{"engine": "vllm"}', encoding="utf-8")
    with pytest.raises(ProbeSetError, match="invalid meta file"):
        load_probe_set(path, ProbeKind.GOLDEN_EXACT)
