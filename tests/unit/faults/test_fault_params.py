"""Params models of every catalog fault (LC-011): camelCase, no typos, cross-field rules.

The experiments in ``experiments/`` are the main fixtures; LC-010 loads them whole.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from llm_chaos.faults.base import FaultParams
from llm_chaos.faults.registry import FaultRegistry, builtin_fault_types

ROOT = Path(__file__).resolve().parents[3]
REGISTRY = FaultRegistry(builtin_fault_types())


def _validate(type_name: str, data: dict[str, Any]) -> FaultParams:
    return REGISTRY.validate_params(type_name, data)


def _example_steps() -> list[tuple[str, dict[str, Any]]]:
    steps = []
    for path in sorted((ROOT / "experiments").glob("*.yaml")):
        for step in yaml.safe_load(path.read_text("utf-8"))["spec"]["faults"]:
            steps.append((step["type"], step["params"]))
    return steps


@pytest.mark.parametrize(("type_name", "params"), _example_steps())
def test_example_experiment_params_validate(type_name: str, params: dict[str, Any]) -> None:
    model = _validate(type_name, params)
    dumped = model.model_dump(by_alias=True, mode="json", exclude_unset=True)
    assert set(dumped) == set(params)  # every given field was understood, nothing renamed


VALID: dict[str, dict[str, Any]] = {
    "api.latency": {"delay": "100ms"},
    "api.error": {},
    "api.stream_cut": {"afterChunks": 3, "mode": "stall"},
    "api.request_mutation": {"set": {"temperature": 1.5}},
    "infra.process_kill": {"target": {"container": "vllm"}},
    "infra.process_pause": {"target": {"pid": 4242}},
    "infra.network": {"target": {"container": "vllm"}, "delay": "50ms", "loss": 0.1},
    "infra.pod_kill": {"gracePeriod": "0s"},
    "gpu.compute_hog": {"utilization": 0.5},
    "gpu.memory_pressure": {"fraction": 0.5},
    "gpu.throttle": {"clocks": {"min": 300, "max": 600}},
    "model.weight_bitflip": {"parameter": "model.layers.0.*"},
    "model.kv_bitflip": {"blocks": {"ids": [1, 2]}},
    "model.prefix_cache_corrupt": {"prefixTokens": [1, 2, 3]},
    "model.activation_noise": {"modules": "model.layers.3.mlp"},
    "comm.straggler": {"ranks": [1], "delay": "20ms"},
    "comm.allreduce_delay": {"ranks": "all", "delay": "5ms"},
    "comm.allreduce_corrupt": {"ranks": [0]},
}


def test_every_type_has_a_minimal_valid_example() -> None:
    assert set(VALID) == set(REGISTRY.names())


@pytest.mark.parametrize(("type_name", "params"), sorted(VALID.items()))
def test_minimal_params_validate_and_round_trip(type_name: str, params: dict[str, Any]) -> None:
    model = _validate(type_name, params)
    again = _validate(type_name, model.model_dump(by_alias=True, mode="json"))
    assert again == model


@pytest.mark.parametrize("type_name", sorted(VALID))
def test_unknown_fields_are_rejected(type_name: str) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _validate(type_name, {**VALID[type_name], "typoField": 1})


INVALID: list[tuple[str, dict[str, Any], str]] = [
    ("api.latency", {}, "delay"),
    ("api.latency", {"delay": "100"}, "invalid duration"),
    ("api.latency", {"delay": "1s", "probability": 1.5}, "less than or equal"),
    ("api.error", {"status": 404}, "status"),
    ("api.request_mutation", {}, "at least one"),
    ("api.request_mutation", {"dropSystemPrompt": True, "truncateSystemPrompt": 10}, "exclusive"),
    ("infra.process_kill", {"target": {}}, "exactly one"),
    ("infra.process_kill", {"target": {"pid": 1}}, "greater than 1"),
    ("infra.process_kill", {"target": {"pid": 9, "container": "x"}}, "exactly one"),
    ("infra.network", {"target": {"container": "x"}}, "at least one"),
    ("infra.network", {"target": {"container": "x"}, "loss": 0.1, "jitter": "5ms"}, "jitter"),
    ("infra.network", {"target": {"container": "x"}, "reorder": 0.1}, "reorders"),
    ("gpu.memory_pressure", {}, "exactly one"),
    ("gpu.memory_pressure", {"bytes": 10, "fraction": 0.1}, "exactly one"),
    ("gpu.throttle", {}, "clocks, powerLimitWatts"),
    ("gpu.throttle", {"clocks": {"min": 900, "max": 300}}, "min must be"),
    ("model.weight_bitflip", {"parameter": "w", "bit": "exponant_msb"}, "bit"),
    ("model.weight_bitflip", {"parameter": "w", "bit": 40}, "bit"),
    ("model.weight_bitflip", {"parameter": "w", "elements": 0}, "elements"),
    ("model.kv_bitflip", {"blocks": {}}, "exactly one"),
    ("model.kv_bitflip", {"blocks": {"count": 1}, "mode": "periodic"}, "periodic needs"),
    ("model.kv_bitflip", {"blocks": {"count": 1}, "interval": "1s"}, "only used"),
    ("model.kv_bitflip", {"blocks": {"count": 1}, "layers": []}, "layers"),
    ("model.kv_bitflip", {"blocks": {"count": 1}, "targetRequests": "some"}, "targetRequests"),
    ("model.prefix_cache_corrupt", {}, "exactly one"),
    ("model.prefix_cache_corrupt", {"prefixFile": "a", "prefixTokens": [1]}, "exactly one"),
    ("comm.straggler", {"delay": "1ms"}, "ranks"),
]


@pytest.mark.parametrize(("type_name", "params", "match"), INVALID)
def test_invalid_params(type_name: str, params: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        _validate(type_name, params)


def test_snake_case_names_work_in_python() -> None:
    model = _validate("model.kv_bitflip", {"blocks": {"count": 2}, "elements_per_block": 3})
    assert model.elements_per_block == 3  # type: ignore[attr-defined]


def test_params_are_frozen() -> None:
    model = _validate("api.latency", {"delay": "1s"})
    with pytest.raises(ValidationError):
        model.delay = timedelta(seconds=2)  # type: ignore[attr-defined]


def test_request_mutation_set_alias() -> None:
    model = _validate("api.request_mutation", {"set": {"model": "other"}})
    assert model.model_dump(by_alias=True)["set"] == {"model": "other"}
