"""Shared building blocks of the spec models: the base config and small annotated types."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

from llm_chaos.durations import Duration

__all__ = ["DnsLabel", "HttpUrlStr", "PositiveDuration", "SpecModel"]


class SpecModel(BaseModel):
    """Base of every spec model: camelCase in YAML, no unknown fields, immutable."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        alias_generator=to_camel,
        populate_by_name=True,
    )


def _positive(value: timedelta) -> timedelta:
    if value <= timedelta(0):
        raise ValueError("duration must be positive")
    return value


def _http_url(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"{value!r} is not an http(s) URL with a host")
    return value


PositiveDuration = Annotated[Duration, AfterValidator(_positive)]
"""A Duration greater than zero."""

HttpUrlStr = Annotated[str, AfterValidator(_http_url)]
"""An ``http://`` or ``https://`` URL with a host, kept exactly as written."""

DnsLabel = Annotated[
    str,
    StringConstraints(max_length=63, pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$"),
    Field(description="Lower-case letters, digits and '-', at most 63 characters."),
]
"""An RFC 1123 label: experiment and fault names."""
