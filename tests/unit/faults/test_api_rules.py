"""API fault rules and executors (LC-016), without a proxy."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from llm_chaos.errors import FaultRejectedError
from llm_chaos.faults.api.executors import ApiError, ApiLatency, ApiStreamCut
from llm_chaos.faults.api.params import ApiErrorParams, ApiLatencyParams, ApiSelectorParams
from llm_chaos.faults.api.rules import ApiRule, ErrorRule, LatencyRule, RequestInfo, StreamCutRule
from llm_chaos.faults.base import FaultContext, FaultHandle, seeded_rng
from llm_chaos.faults.registry import default_registry

NOW = datetime(2026, 1, 1, tzinfo=UTC)
REQ = RequestInfo("POST", "/v1/chat/completions", {"x-tenant": "a"}, model="m")


def _rule(**selector: Any) -> ApiRule:
    return ApiRule("f", ApiSelectorParams.model_validate(selector), seeded_rng(1, "f"))


@pytest.mark.parametrize(
    ("selector", "request_", "hit"),
    [
        ({}, REQ, True),
        ({"path": "/v1/chat/*"}, REQ, True),
        ({"path": "/v1/completions"}, REQ, False),
        ({"model": "m"}, REQ, True),
        ({"model": "other"}, REQ, False),
        ({"headerMatch": {"X-Tenant": "a"}}, REQ, True),
        ({"headerMatch": {"X-Tenant": "b"}}, REQ, False),
        ({"excludeCanary": True}, REQ, True),
        (
            {"excludeCanary": True},
            RequestInfo("POST", "/v1/completions", {"x-llmchaos-canary": "1"}),
            False,
        ),
        ({}, RequestInfo("POST", "/", {"x-llmchaos-canary": "1"}), True),
        ({"probability": 0.0}, REQ, False),
    ],
)
def test_selector(selector: dict[str, Any], request_: RequestInfo, hit: bool) -> None:
    rule = _rule(**selector)
    assert rule.matches(request_) is hit
    assert rule.hits == int(hit)


def test_probability_draws_only_for_otherwise_matching_requests() -> None:
    rule = _rule(probability=0.5, path="/v1/chat/*")
    other = RequestInfo("GET", "/v1/models")
    hits = []
    for _ in range(20):
        assert not rule.matches(other)
        hits.append(rule.matches(REQ))
    assert hits == [x < 0.5 for x in seeded_rng(1, "f").random(20)]


def test_canary_flag() -> None:
    assert RequestInfo("GET", "/", {"x-llmchaos-canary": " 1 "}).canary
    assert not RequestInfo("GET", "/", {"x-llmchaos-canary": "true"}).canary


def test_latency_delay_never_negative() -> None:
    p = ApiLatencyParams.model_validate({"delay": "10ms", "jitter": "1s"})
    rule = LatencyRule("f", p, seeded_rng(2, "f"), params=p)
    delays = [rule.draw_delay() for _ in range(200)]
    assert min(delays) == 0.0
    assert max(delays) <= 1.01


def test_error_response_default_body() -> None:
    p = ApiErrorParams.model_validate({"status": 504, "retryAfter": "30s"})
    status, headers, body = ErrorRule("f/1", p, seeded_rng(1, "f"), params=p).response()
    assert status == 504
    assert dict(headers)["retry-after"] == "30"
    assert dict(headers)["content-length"] == str(len(body))
    error = json.loads(body)["error"]
    assert error == {
        "message": "injected by llm-chaos fault f/1",
        "type": "gateway_timeout",
        "code": 504,
    }


class FakeTable:
    def __init__(self) -> None:
        self.rules: dict[str, ApiRule] = {}

    def add(self, rule: ApiRule) -> None:
        self.rules[rule.fault_id] = rule

    def remove(self, fault_id: str) -> None:
        self.rules.pop(fault_id, None)


def _ctx(runtime: object) -> FaultContext:
    return FaultContext("f/1", 5, seeded_rng(5, "f/1"), "exp", runtime)


@pytest.mark.parametrize(
    ("cls", "params", "rule_type"),
    [
        (ApiLatency, {"delay": "1s"}, LatencyRule),
        (ApiError, {}, ErrorRule),
        (ApiStreamCut, {"afterChunks": 3}, StreamCutRule),
    ],
)
def test_executor_adds_and_removes_its_rule(
    cls: type[ApiLatency] | type[ApiError] | type[ApiStreamCut],
    params: dict[str, Any],
    rule_type: type[ApiRule],
) -> None:
    table = FakeTable()
    fault = cls(cls.info.params_model.model_validate(params), _ctx(table))  # type: ignore[arg-type]
    fault.validate()
    handle = FaultHandle("f/1", cls.info.type_name, NOW)
    fault.inject(handle)
    assert isinstance(table.rules["f/1"], rule_type)
    assert handle.details["selector"] == {
        "probability": 1.0,
        "path": None,
        "model": None,
        "excludeCanary": False,
    }
    fault.recover(handle)
    fault.recover(handle)  # idempotent
    assert table.rules == {}
    assert handle.recovered


def test_recover_before_inject_is_a_no_op() -> None:
    table = FakeTable()
    fault = ApiError(ApiErrorParams(), _ctx(table))
    handle = FaultHandle("f/1", "api.error", NOW)
    fault.recover(handle)
    assert handle.recovered


def test_executors_refuse_to_run_outside_the_proxy() -> None:
    fault = ApiError(ApiErrorParams(), _ctx(None))
    with pytest.raises(FaultRejectedError, match="only inside the gateway proxy"):
        fault.validate()


@pytest.mark.parametrize("name", ["api.latency", "api.error", "api.stream_cut"])
def test_registry_loads_the_executors(name: str) -> None:
    cls = default_registry().load_executor(name)
    assert cls.info.type_name == name
    assert cls.info.card == "LC-016"
