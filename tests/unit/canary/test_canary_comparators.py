"""Answer comparators (LC-019)."""

from __future__ import annotations

import pytest
from pydantic import JsonValue

from llm_chaos.canary.comparators import compare
from llm_chaos.canary.golden import Match


@pytest.mark.parametrize(
    ("match", "expected", "actual", "ok"),
    [
        ("exact", "391", "391", True),
        ("exact", "391", "391\n", False),
        ("exact", "Au", "au", False),
        ("exact_stripped", "391", "  391\n", True),
        ("exact_stripped", "apple kiwi", "apple  kiwi", False),
        ("regex", r"\d{3}", " 391 ", True),
        ("regex", r"\d{3}", "391 is it", False),  # the whole answer must match
        ("regex", r"yes|no", "No", False),
        ("numeric", "391", "391", True),
        ("numeric", 391, "The answer is 391.", True),
        ("numeric", "1024", "1,024", True),
        ("numeric", 0.5, "0.50", True),
        ("numeric", "-12", "-12", True),
        ("numeric", "391", "392", False),
        ("numeric", "391", "3#1", False),  # a corrupted digit splits the number in two
        ("numeric", "391", "about 390 or 391", False),
        ("numeric", "391", "no idea", False),
        ("json", {"city": "Tokyo"}, '{"city": "Tokyo"}', True),
        ("json", {"city": "Tokyo"}, ' {"city":"Tokyo"}\n', True),
        ("json", {"city": "Tokyo"}, '```json\n{"city": "Tokyo"}\n```', True),
        ("json", {"city": "Tokyo"}, '{"city": "Kyoto"}', False),
        ("json", {"city": "Tokyo"}, '{"city": "Tokyo", "x": 1}', False),
        ("json", {"city": "Tokyo"}, "city: Tokyo", False),
        ("json", [1, 2], "[1, 2]", True),
    ],
)
def test_compare(match: Match, expected: JsonValue, actual: str, ok: bool) -> None:
    result = compare(match, expected, actual)
    assert result.ok is ok
    assert (result.reason == "") is ok


def test_reasons_name_both_sides_and_truncate() -> None:
    result = compare("exact_stripped", "391", "x" * 500)
    assert "'391'" in result.reason
    assert "…" in result.reason
    assert len(result.reason) < 200
    assert "found 2" in compare("numeric", "1", "1 and 2").reason
    assert "not JSON" in compare("json", {}, "{").reason
