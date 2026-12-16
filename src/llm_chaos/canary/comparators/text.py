"""Compare a generated answer with the expected one: exact, regex, numeric or JSON.

Each rule is strict about the content and lenient only about wrapping that a correct model
adds anyway (surrounding whitespace, a final period after a number, a Markdown code fence
around JSON), so a pass means the answer is right and a fail means it is wrong.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

from pydantic import JsonValue

from llm_chaos.canary.golden.records import Match

__all__ = ["Comparison", "compare"]

_NUMBER = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")
_FENCE = re.compile(r"^```[A-Za-z0-9_-]*\s*\n?(.*?)\n?\s*```$", re.DOTALL)
_SHOWN = 120


@dataclass(frozen=True)
class Comparison:
    """The verdict of one comparison.

    Attributes:
        ok: The answer is right.
        reason: Why it is wrong; empty when ``ok``.
    """

    ok: bool
    reason: str = ""


def compare(match: Match, expected: JsonValue, actual: str) -> Comparison:
    """Compare ``actual`` with ``expected`` under rule ``match``.

    - ``exact``: byte-for-byte equal.
    - ``exact_stripped``: equal after stripping surrounding whitespace.
    - ``regex``: ``expected`` matches the whole stripped answer.
    - ``numeric``: the answer holds exactly one number, equal to ``expected`` (thousands
      separators allowed, relative tolerance 1e-9).
    - ``json``: the answer, without a surrounding code fence, parses to a value equal to
      ``expected``.
    """
    if match == "exact":
        return _equal(actual == expected, expected, actual)
    if match == "exact_stripped":
        return _equal(actual.strip() == str(expected).strip(), expected, actual)
    if match == "regex":
        ok = re.fullmatch(str(expected), actual.strip(), re.DOTALL) is not None
        return Comparison(ok, "" if ok else f"{_show(actual)} does not match /{expected}/")
    if match == "numeric":
        return _numeric(expected, actual)
    return _json(expected, actual)


def _equal(ok: bool, expected: JsonValue, actual: str) -> Comparison:
    return Comparison(ok, "" if ok else f"expected {_show(str(expected))}, got {_show(actual)}")


def _numeric(expected: JsonValue, actual: str) -> Comparison:
    found = _NUMBER.findall(actual)
    if len(found) != 1:
        return Comparison(False, f"expected one number, found {len(found)} in {_show(actual)}")
    got = float(found[0].replace(",", ""))
    want = float(str(expected).strip()) if isinstance(expected, str) else float(str(expected))
    ok = math.isclose(got, want, rel_tol=1e-9, abs_tol=1e-9)
    return Comparison(ok, "" if ok else f"expected {want:g}, got {got:g}")


def _json(expected: JsonValue, actual: str) -> Comparison:
    text = actual.strip()
    if fenced := _FENCE.match(text):
        text = fenced.group(1).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return Comparison(False, f"not JSON: {_show(actual)}")
    ok = value == expected
    return Comparison(
        ok, "" if ok else f"expected {_show(json.dumps(expected))}, got {_show(text)}"
    )


def _show(text: str) -> str:
    return repr(text if len(text) <= _SHOWN else text[:_SHOWN] + "…")
