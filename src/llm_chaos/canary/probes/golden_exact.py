"""C-01 ``golden_exact``: a prompt with a verifiable answer, compared with the expected one."""

from __future__ import annotations

import time

from llm_chaos.canary.comparators import compare
from llm_chaos.canary.errors import ProbeRequestError
from llm_chaos.canary.golden.records import GoldenExactRecord
from llm_chaos.canary.probes.base import ProbeContext, complete, error_result, verdict
from llm_chaos.canary.results import ProbeResult
from llm_chaos.spec import ProbeKind

__all__ = ["run_golden_exact"]


async def run_golden_exact(record: GoldenExactRecord, ctx: ProbeContext) -> ProbeResult:
    """Ask ``record``'s prompt and judge the answer with ``record.match``."""
    started = time.perf_counter()
    try:
        completion = await complete(
            ctx, messages=record.messages, prompt=record.prompt, max_tokens=record.max_tokens
        )
    except ProbeRequestError as exc:
        elapsed = time.perf_counter() - started
        return error_result(ctx, ProbeKind.GOLDEN_EXACT, record.id, exc, elapsed)
    result = compare(record.match, record.expected, completion.text)
    details = {"match": record.match, "actual": completion.text, "reason": result.reason}
    return verdict(ctx, ProbeKind.GOLDEN_EXACT, record.id, completion, result.ok, details)
