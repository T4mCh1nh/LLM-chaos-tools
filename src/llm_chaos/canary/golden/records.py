"""Probe-set records (docs/05-canary-detection.md, "Golden set format").

One model per probe kind that this version can run. Fields are camelCase in the JSONL files,
like the experiment spec.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, JsonValue, model_validator

from llm_chaos.spec.base import SpecModel

__all__ = [
    "ChatMessage",
    "EchoChecksumRecord",
    "GoldenExactRecord",
    "Match",
    "NonceAlphabet",
    "ProbeRecord",
]

Match = Literal["exact", "exact_stripped", "regex", "numeric", "json"]
"""How a probe compares the answer with what it expects (see ``canary.comparators``)."""

NonceAlphabet = Literal["base32", "hex", "alnum"]
"""Characters of an ``echo_checksum`` nonce."""

_NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?")


class ChatMessage(SpecModel):
    """One chat message of a probe prompt."""

    role: Literal["system", "user", "assistant"]
    content: str


class _RecordBase(SpecModel):
    id: str = Field(min_length=1)
    max_tokens: int = Field(default=32, ge=1)
    tags: list[str] = Field(default_factory=list)


class GoldenExactRecord(_RecordBase):
    """C-01: a short prompt with a verifiable answer, run at temperature 0.

    Exactly one of ``messages`` (chat completion) or ``prompt`` (raw completion) is set.

    Attributes:
        expected: The right answer: a string, a number for ``numeric``, any JSON value for
            ``json``.
        match: How the answer is compared with ``expected``.
        min_margin: Filled in by the builder (LC-018); informative here.
    """

    kind: Literal["golden_exact"]
    messages: list[ChatMessage] | None = Field(default=None, min_length=1)
    prompt: str | None = Field(default=None, min_length=1)
    expected: JsonValue
    match: Match
    min_margin: float | None = None

    @model_validator(mode="after")
    def _check(self) -> GoldenExactRecord:
        if (self.messages is None) == (self.prompt is None):
            raise ValueError("set exactly one of messages, prompt")
        if self.match in ("exact", "exact_stripped", "regex") and not isinstance(
            self.expected, str
        ):
            raise ValueError(f"match {self.match} needs a string expected")
        if self.match == "regex":
            try:
                re.compile(str(self.expected))
            except re.error as exc:
                raise ValueError(f"expected is not a valid regex: {exc}") from None
        if self.match == "numeric" and not _is_number(self.expected):
            raise ValueError("match numeric needs a number, or a string that is one number")
        return self


class EchoChecksumRecord(_RecordBase):
    """C-05: ask the engine to repeat a fresh random nonce. No baseline is needed.

    Attributes:
        template: The user message; ``{nonce}`` is replaced by the nonce.
        nonce_length: Characters in the nonce.
        nonce_alphabet: Which characters the nonce draws from.
        match: ``exact`` or ``exact_stripped``.
    """

    kind: Literal["echo_checksum"]
    template: str
    nonce_length: int = Field(default=24, ge=4, le=256)
    nonce_alphabet: NonceAlphabet = "base32"
    match: Literal["exact", "exact_stripped"] = "exact_stripped"

    @model_validator(mode="after")
    def _check(self) -> EchoChecksumRecord:
        if self.template.count("{nonce}") != 1:
            raise ValueError("template must contain {nonce} exactly once")
        return self


ProbeRecord = GoldenExactRecord | EchoChecksumRecord
"""A record of a kind this version can run."""


def _is_number(value: JsonValue) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return True
    return isinstance(value, str) and _NUMBER.fullmatch(value.strip()) is not None
