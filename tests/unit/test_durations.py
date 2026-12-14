"""The shared Duration type (LC-011): parsing, formatting, JSON Schema."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import BaseModel, ValidationError

from llm_chaos.durations import Duration, format_duration, parse_duration


class _Model(BaseModel):
    d: Duration


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("500ms", timedelta(milliseconds=500)),
        ("30s", timedelta(seconds=30)),
        ("5m", timedelta(minutes=5)),
        ("1h", timedelta(hours=1)),
        ("0s", timedelta(0)),
        (" 90s ", timedelta(seconds=90)),
    ],
)
def test_parse(text: str, expected: timedelta) -> None:
    assert parse_duration(text) == expected


@pytest.mark.parametrize("bad", ["30", 30, 1.5, True, None, "1.5s", "-1s", "5 m", "1d", "s", ""])
def test_parse_rejects(bad: object) -> None:
    with pytest.raises(ValueError, match="duration"):
        parse_duration(bad)


def test_timedelta_passes_through_but_not_negative() -> None:
    assert parse_duration(timedelta(seconds=3)) == timedelta(seconds=3)
    with pytest.raises(ValueError, match="negative"):
        parse_duration(timedelta(seconds=-1))


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (timedelta(hours=2), "2h"),
        (timedelta(minutes=90), "90m"),
        (timedelta(seconds=300), "5m"),
        (timedelta(seconds=61), "61s"),
        (timedelta(milliseconds=1500), "1500ms"),
        (timedelta(0), "0s"),
        (timedelta(microseconds=1500), "1ms"),
    ],
)
def test_format(value: timedelta, text: str) -> None:
    assert format_duration(value) == text


@pytest.mark.parametrize("text", ["500ms", "30s", "5m", "1h", "61s", "1500ms"])
def test_round_trip_through_a_model(text: str) -> None:
    model = _Model.model_validate({"d": text})
    assert model.model_dump(mode="json") == {"d": format_duration(parse_duration(text))}
    assert _Model.model_validate(model.model_dump(mode="json")) == model
    assert isinstance(model.model_dump()["d"], timedelta)  # python mode keeps the timedelta


def test_error_names_the_field() -> None:
    with pytest.raises(ValidationError) as info:
        _Model.model_validate({"d": 30})
    assert info.value.errors()[0]["loc"] == ("d",)


def test_json_schema_is_a_string_pattern() -> None:
    schema = _Model.model_json_schema()["properties"]["d"]
    assert schema["type"] == "string"
    assert "pattern" in schema
