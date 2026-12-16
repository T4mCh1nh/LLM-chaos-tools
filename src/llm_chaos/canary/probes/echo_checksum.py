"""C-05 ``echo_checksum``: ask the engine to repeat a fresh random nonce, character for character.

A new nonce each run means the answer can never come from a cache of earlier answers, and
no baseline is needed: the expected output is the nonce itself.
"""

from __future__ import annotations

import string
import time

import numpy as np

from llm_chaos.canary.comparators import compare
from llm_chaos.canary.errors import ProbeRequestError
from llm_chaos.canary.golden.records import ChatMessage, EchoChecksumRecord, NonceAlphabet
from llm_chaos.canary.probes.base import ProbeContext, complete, error_result, verdict
from llm_chaos.canary.results import ProbeResult
from llm_chaos.spec import ProbeKind

__all__ = ["ALPHABETS", "make_nonce", "run_echo_checksum"]

ALPHABETS: dict[NonceAlphabet, str] = {
    "base32": string.ascii_uppercase + "234567",  # RFC 4648
    "hex": "0123456789abcdef",
    "alnum": string.ascii_letters + string.digits,
}


def make_nonce(length: int, alphabet: NonceAlphabet, rng: np.random.Generator) -> str:
    """Draw ``length`` characters of ``alphabet`` from ``rng``."""
    chars = ALPHABETS[alphabet]
    return "".join(chars[i] for i in rng.integers(len(chars), size=length))


async def run_echo_checksum(
    record: EchoChecksumRecord, ctx: ProbeContext, rng: np.random.Generator
) -> ProbeResult:
    """Send ``record.template`` with a nonce drawn from ``rng`` and check the echo."""
    nonce = make_nonce(record.nonce_length, record.nonce_alphabet, rng)
    message = ChatMessage(role="user", content=record.template.replace("{nonce}", nonce))
    started = time.perf_counter()
    try:
        completion = await complete(ctx, messages=[message], max_tokens=record.max_tokens)
    except ProbeRequestError as exc:
        elapsed = time.perf_counter() - started
        return error_result(ctx, ProbeKind.ECHO_CHECKSUM, record.id, exc, elapsed)
    result = compare(record.match, nonce, completion.text)
    details = {"nonce": nonce, "actual": completion.text, "reason": result.reason}
    return verdict(ctx, ProbeKind.ECHO_CHECKSUM, record.id, completion, result.ok, details)
