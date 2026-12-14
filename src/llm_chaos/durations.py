"""The ``Duration`` type shared by fault params, the experiment spec and FCP payloads.

A duration is written as an integer with a unit: ``500ms``, ``30s``, ``5m`` or ``1h``. Bare
numbers are rejected so that ``ttl: 30`` can never mean "30 what?". Inside the code it is a
``datetime.timedelta``; it is written back with the largest unit that keeps it exact.

Like ``llm_chaos.errors``, this module is shared by every package and imports nothing from
them (docs/03-architecture.md, "Layering rules").
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Annotated

from pydantic import BeforeValidator, PlainSerializer, WithJsonSchema

__all__ = ["DURATION_PATTERN", "Duration", "format_duration", "parse_duration"]

DURATION_PATTERN = r"^[0-9]+(ms|s|m|h)$"
_DURATION_RE = re.compile(r"([0-9]+)(ms|s|m|h)")
_UNITS: dict[str, timedelta] = {
    "h": timedelta(hours=1),
    "m": timedelta(minutes=1),
    "s": timedelta(seconds=1),
    "ms": timedelta(milliseconds=1),
}


def parse_duration(value: object) -> timedelta:
    """Parse ``500ms | 30s | 5m | 1h`` into a ``timedelta``.

    A ``timedelta`` passes through unchanged, so Python callers can build models directly.

    Raises:
        ValueError: For a bare number, an unknown unit, a negative duration or any other text.
            Pydantic turns it into a validation error that names the field.
    """
    if isinstance(value, timedelta):
        if value < timedelta(0):
            raise ValueError(f"duration must not be negative, got {value}")
        return value
    if isinstance(value, bool) or not isinstance(value, str):
        raise ValueError(
            f"duration must be a string with a unit (500ms, 30s, 5m, 1h), got {value!r}"
        )
    match = _DURATION_RE.fullmatch(value.strip())
    if match is None:
        raise ValueError(f"invalid duration {value!r}: use an integer and ms, s, m or h")
    number, unit = match.groups()
    return int(number) * _UNITS[unit]


def format_duration(value: timedelta) -> str:
    """Write a ``timedelta`` back as a duration string, in the largest exact unit.

    Sub-millisecond parts cannot be written, so they are rounded down to the millisecond.
    """
    millis = value // timedelta(milliseconds=1)
    for unit in ("h", "m", "s"):
        size = _UNITS[unit] // timedelta(milliseconds=1)
        if millis and millis % size == 0:
            return f"{millis // size}{unit}"
    if millis == 0:
        return "0s"
    return f"{millis}ms"


Duration = Annotated[
    timedelta,
    BeforeValidator(parse_duration),
    PlainSerializer(format_duration, return_type=str, when_used="json"),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": DURATION_PATTERN,
            "description": "An integer with a unit: 500ms, 30s, 5m or 1h.",
            "examples": ["500ms", "30s", "5m", "1h"],
        }
    ),
]
"""A ``timedelta`` read from and written as ``500ms | 30s | 5m | 1h``."""
