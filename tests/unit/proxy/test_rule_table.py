"""The proxy's rule table (LC-016)."""

from __future__ import annotations

import pytest

from llm_chaos.faults.api.params import ApiLatencyParams, StreamCutParams
from llm_chaos.faults.api.rules import ApiRuleTable, LatencyRule, StreamCutRule
from llm_chaos.faults.base import seeded_rng
from llm_chaos.proxy import RuleTable


def _latency(fault_id: str, **params: object) -> LatencyRule:
    p = ApiLatencyParams.model_validate({"delay": "1s", **params})
    return LatencyRule(fault_id, p, seeded_rng(1, fault_id), params=p)


def test_add_and_remove() -> None:
    table = RuleTable()
    assert isinstance(table, ApiRuleTable)
    assert not table.rules
    first, second = _latency("a"), _latency("b", model="m")
    table.add(first)
    assert not table.needs_model
    table.add(second)
    assert table.rules == (first, second)
    assert table.needs_model
    with pytest.raises(ValueError, match="already"):
        table.add(_latency("a"))
    table.remove("a")
    table.remove("a")  # idempotent
    assert table.rules == (second,)
    assert len(table) == 1


def test_remove_releases_stalled_streams() -> None:
    table = RuleTable()
    p = StreamCutParams(mode="stall")
    rule = StreamCutRule("s", p, seeded_rng(1, "s"), params=p)
    table.add(rule)
    snapshot = table.rules
    table.remove("s")
    assert rule.released.is_set()
    assert snapshot == (rule,)  # a request in flight keeps what it saw
