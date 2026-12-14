"""Spec models (LC-010): local rules of single objects, and the cross-field checks."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from llm_chaos.faults.registry import FaultRegistry, builtin_fault_types
from llm_chaos.spec import (
    CanarySpec,
    Condition,
    InvalidSpecError,
    LoadSpec,
    SpecIssue,
    parse_experiment,
)
from llm_chaos.spec.base import SpecModel
from llm_chaos.spec.targets import EngineTarget


def _spec(**overrides: Any) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "targets": {
            "engine": {
                "baseUrl": "http://localhost:8000",
                "model": "m",
                "control": ["http://localhost:9410"],
            },
            "node": {"control": "http://localhost:9402"},
            "k8s": {"namespace": "llmchaos-lab", "selector": "app=vllm"},
        },
        "canary": {
            "via": "engine",
            "probeSets": [{"ref": "x.jsonl", "kind": "golden_exact", "interval": "5s"}],
        },
        "steadyState": {
            "hypotheses": [{"name": "ok", "canary": "pass_ratio", "op": ">=", "value": 0.9}]
        },
        "faults": [
            {
                "name": "flip",
                "type": "model.weight_bitflip",
                "injector": "engine",
                "start": "0s",
                "duration": "30s",
                "ttl": "60s",
                "params": {"parameter": "w"},
            }
        ],
    }
    spec.update(overrides)
    return {
        "apiVersion": "llmchaos.dev/v1alpha1",
        "kind": "Experiment",
        "metadata": {"name": "t"},
        "spec": spec,
    }


def _issues(data: dict[str, Any], registry: FaultRegistry | None = None) -> list[SpecIssue]:
    with pytest.raises(InvalidSpecError) as info:
        parse_experiment(data, registry=registry)
    return info.value.issues


def test_minimal_spec_is_valid() -> None:
    exp = parse_experiment(_spec())
    assert exp.spec.faults[0].params["bit"] == "exponent_msb"


def test_engine_injector_and_pod_kill_find_their_targets() -> None:
    faults = [
        {"name": "kill", "type": "infra.pod_kill", "injector": "k8s", "start": "0s", "ttl": "60s"},
        {
            "name": "hog",
            "type": "gpu.compute_hog",
            "injector": "node",
            "start": "0s",
            "duration": "10s",
            "ttl": "60s",
        },
    ]
    exp = parse_experiment(_spec(faults=faults))
    assert [f.name for f in exp.spec.faults] == ["kill", "hog"]


def test_missing_k8s_target() -> None:
    data = _spec(
        faults=[
            {
                "name": "kill",
                "type": "infra.pod_kill",
                "injector": "k8s",
                "start": "0s",
                "ttl": "60s",
            }
        ]
    )
    del data["spec"]["targets"]["k8s"]
    [issue] = _issues(data)
    assert issue.path == "spec.faults.0.injector"
    assert "targets.k8s" in issue.message


def test_via_proxy_needs_a_proxy_target() -> None:
    data = _spec()
    data["spec"]["canary"]["via"] = "proxy"
    [issue] = _issues(data)
    assert issue.path == "spec.canary.via"


def test_canary_condition_needs_a_canary() -> None:
    data = _spec()
    del data["spec"]["canary"]
    [issue] = _issues(data)
    assert issue.path == "spec.steadyState.hypotheses.0.canary"


def test_snapshots_need_prometheus() -> None:
    data = _spec(report={"snapshot": [{"name": "p99", "promql": "up"}]})
    [issue] = _issues(data)
    assert issue.path == "spec.report.snapshot"


def test_unknown_type_still_checks_the_rest() -> None:
    data = _spec()
    data["spec"]["faults"][0]["type"] = "model.nope"
    data["spec"]["faults"][0]["ttl"] = "10s"
    paths = {i.path for i in _issues(data)}
    assert paths == {"spec.faults.0.type", "spec.faults.0.ttl"}


def test_custom_registry_is_used() -> None:
    registry = FaultRegistry(i for i in builtin_fault_types() if i.layer != "model")
    [issue] = _issues(_spec(), registry)
    assert issue.path == "spec.faults.0.type"


@pytest.mark.parametrize(
    ("model", "data", "match"),
    [
        (LoadSpec, {"pattern": "burst"}, "burst is required"),
        (LoadSpec, {"burst": {"on": "1s", "off": "1s", "multiplier": 2}}, "only then"),
        (LoadSpec, {"rps": 0}, "greater than 0"),
        (CanarySpec, {"mode": "external"}, "url is required"),
        (CanarySpec, {}, "at least one probe set"),
        (
            CanarySpec,
            {"probeSets": [{"ref": "x", "kind": "golden_exact", "interval": "0s"}]},
            "positive",
        ),
        (
            CanarySpec,
            {
                "probeSets": [{"ref": "x", "kind": "golden_exact", "interval": "5s"}],
                "detectors": [
                    {
                        "name": "d",
                        "kind": "cusum",
                        "signal": "logprob_drift",
                        "params": {"k": 0.5, "h": 5},
                    },
                    {
                        "name": "d",
                        "kind": "cusum",
                        "signal": "logprob_drift",
                        "params": {"k": 0.5, "h": 5},
                    },
                ],
            },
            "unique",
        ),
        (Condition, {"name": "x", "op": ">", "value": 1}, "exactly one"),
        (Condition, {"name": "x", "canary": "pass_ratio", "op": "=>", "value": 1}, "op"),
        (EngineTarget, {"baseUrl": "localhost:8000", "model": "m"}, "http"),
    ],
)
def test_local_rules(model: type[SpecModel], data: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        model.model_validate(data)


def test_ewma_detector_params() -> None:
    canary = CanarySpec.model_validate(
        {
            "probeSets": [{"ref": "x", "kind": "golden_exact", "interval": "2s"}],
            "detectors": [
                {
                    "name": "g",
                    "kind": "ewma",
                    "signal": "pass_ratio",
                    "params": {"alpha": 0.2, "below": 0.9},
                }
            ],
        }
    )
    assert canary.detectors[0].kind == "ewma"
    with pytest.raises(ValidationError, match="alpha"):
        CanarySpec.model_validate(
            {
                "probeSets": [{"ref": "x", "kind": "golden_exact", "interval": "2s"}],
                "detectors": [
                    {"name": "g", "kind": "ewma", "signal": "pass_ratio", "params": {"below": 0.9}}
                ],
            }
        )


def test_external_canary_needs_no_probe_sets() -> None:
    canary = CanarySpec.model_validate({"mode": "external", "url": "http://localhost:9500"})
    assert canary.probe_sets == []


def test_issue_format() -> None:
    issue = SpecIssue(("spec", "faults", 0), "bad", 7)
    assert issue.format("x.yaml") == "x.yaml:7: spec.faults.0: bad"
    assert SpecIssue(("a",), "bad", 3).format() == "line 3: a: bad"
    assert SpecIssue((), "bad").format() == "(root): bad"
