"""Experiment spec loader (LC-010): examples, invalid fixtures, resolution, JSON Schema."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
import yaml

from llm_chaos.errors import SpecError
from llm_chaos.spec import (
    Experiment,
    InvalidSpecError,
    dump_resolved,
    export_json_schema,
    load_experiment,
    parse_experiment,
)

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = sorted((ROOT / "experiments").glob("*.yaml"))
INVALID = sorted((Path(__file__).parent / "fixtures" / "invalid").glob("*.yaml"))
SCHEMA_FILE = ROOT / "docs" / "schema" / "experiment.v1alpha1.json"


def _expectation(path: Path) -> tuple[str, str]:
    first = path.read_text("utf-8").splitlines()[0]
    assert first.startswith("# expect: "), f"{path.name} needs an '# expect: path | message' line"
    field_path, message = first.removeprefix("# expect: ").split(" | ", 1)
    return field_path, message


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_every_example_loads_and_round_trips(path: Path) -> None:
    exp = load_experiment(path)
    assert exp.spec.seed is not None
    text = dump_resolved(exp)
    assert parse_experiment(yaml.safe_load(text)) == exp
    assert dump_resolved(parse_experiment(yaml.safe_load(text))) == text


def test_there_are_enough_invalid_fixtures() -> None:
    assert len(INVALID) >= 10


@pytest.mark.parametrize("path", INVALID, ids=lambda p: p.stem)
def test_invalid_fixture_fails_with_its_field_path(path: Path) -> None:
    field_path, message = _expectation(path)
    with pytest.raises(InvalidSpecError) as info:
        load_experiment(path)
    issues = info.value.issues
    matching = [i for i in issues if i.path == field_path and message in i.message]
    assert matching, f"expected {field_path}: {message!r}, got:\n{info.value}"
    assert all(i.line is not None for i in issues)
    assert str(path) in str(info.value)


def test_error_message_names_file_line_and_path() -> None:
    path = next(p for p in INVALID if p.stem == "ttl-less-than-duration")
    with pytest.raises(InvalidSpecError) as info:
        load_experiment(path)
    issue = info.value.issues[0]
    fault_line = (
        path.read_text("utf-8")
        .splitlines()
        .index(next(line for line in path.read_text("utf-8").splitlines() if "- {name: f" in line))
    )
    assert issue.line == fault_line + 1
    assert f"{path}:{issue.line}: spec.faults.0.ttl:" in str(info.value)


def test_all_problems_are_reported_together() -> None:
    data = yaml.safe_load(EXAMPLES[0].read_text("utf-8"))
    data["spec"]["faults"][0]["ttl"] = "10s"  # < duration 90s
    data["spec"]["faults"][0]["params"]["probability"] = 3
    data["spec"]["targets"].pop("prometheus")  # the abort condition uses promql
    with pytest.raises(InvalidSpecError) as info:
        parse_experiment(data)
    paths = {i.path for i in info.value.issues}
    assert paths == {"spec.faults.0.ttl", "spec.faults.0.params.probability", "spec.abort.0.promql"}
    assert all(i.line is None for i in info.value.issues)  # no file, no lines


def test_missing_seed_is_generated_and_recorded() -> None:
    data = yaml.safe_load(EXAMPLES[0].read_text("utf-8"))
    del data["spec"]["seed"]
    exp = parse_experiment(data, seed_factory=lambda: 99)
    assert exp.spec.seed == 99
    assert "seed: 99" in dump_resolved(exp)
    assert parse_experiment(data).spec.seed is not None  # default: OS entropy


def test_params_defaults_are_resolved() -> None:
    exp = load_experiment(ROOT / "experiments" / "40-process-kill.yaml")
    assert exp.spec.faults[0].params == {
        "target": {"container": "llmchaos-lab-vllm-1"},
        "signal": "SIGKILL",
    }
    exp = load_experiment(ROOT / "experiments" / "00-smoke-latency.yaml")
    params = exp.spec.faults[0].params
    assert params["where"] == "before_upstream"
    assert params["headerMatch"] == {}


def test_spec_defaults_are_filled() -> None:
    exp = load_experiment(ROOT / "experiments" / "40-process-kill.yaml")
    assert exp.spec.steady_state.eval_interval.total_seconds() == 5
    assert exp.spec.report.formats == ["html", "json"]
    assert exp.spec.recovery.actions == []
    assert "evalInterval: 5s" in dump_resolved(exp)


def test_file_errors() -> None:
    with pytest.raises(SpecError, match="cannot read"):
        load_experiment(ROOT / "experiments" / "nope.yaml")


@pytest.mark.parametrize(("text", "match"), [("a: [1", "not valid YAML"), ("- 1\n", "mapping")])
def test_yaml_errors(tmp_path: Path, text: str, match: str) -> None:
    path = tmp_path / "x.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SpecError, match=match):
        load_experiment(path)


def test_json_schema_file_is_current() -> None:
    schema = export_json_schema()
    if os.environ.get("LLMCHAOS_UPDATE_SCHEMA") == "1":
        SCHEMA_FILE.parent.mkdir(parents=True, exist_ok=True)
        SCHEMA_FILE.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    refresh = "refresh it: LLMCHAOS_UPDATE_SCHEMA=1 uv run pytest tests/unit/spec"
    assert SCHEMA_FILE.exists(), refresh
    assert json.loads(SCHEMA_FILE.read_text("utf-8")) == schema, f"schema is stale; {refresh}"


def test_json_schema_shape() -> None:
    schema: dict[str, Any] = export_json_schema()
    assert schema["$id"].endswith("experiment.v1alpha1.json")
    assert set(schema["required"]) == {"apiVersion", "kind", "metadata", "spec"}
    assert schema["additionalProperties"] is False
    step = schema["$defs"]["FaultStep"]["properties"]
    assert step["ttl"]["type"] == "string"
    assert "steadyState" in schema["$defs"]["ExperimentSpec"]["properties"]


def test_experiment_is_immutable() -> None:
    exp = load_experiment(EXAMPLES[0])
    with pytest.raises(ValueError, match="frozen"):
        exp.kind = "Other"  # type: ignore[misc]
    assert isinstance(exp, Experiment)
