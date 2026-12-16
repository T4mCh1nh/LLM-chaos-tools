"""A fake engine behind an in-process client, and probe sets its fixed answers can pass."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from fakes.fake_engine import FakeEngine, create_fake_engine
from llm_chaos.spec import CanarySpec

MODEL = "fake-model"

GOLDEN = [
    {
        "id": "sum-numeric",
        "kind": "golden_exact",
        "messages": [{"role": "user", "content": "What is 2 + 3?"}],
        "expected": "5",
        "match": "numeric",
        "maxTokens": 8,
    },
    {
        "id": "sum-exact",
        "kind": "golden_exact",
        "messages": [
            {"role": "system", "content": "Answer with the number only."},
            {"role": "user", "content": "What is 10 + 20?"},
        ],
        "expected": "30",
        "match": "exact_stripped",
        "maxTokens": 8,
    },
    {
        "id": "sum-regex",
        "kind": "golden_exact",
        "prompt": "What is 7 + 8?",
        "expected": r"1\d",
        "match": "regex",
        "maxTokens": 8,
    },
    {
        "id": "echo",
        "kind": "echo_checksum",
        "template": "Repeat exactly: {nonce}",
        "nonceLength": 24,
        "maxTokens": 32,
    },
]


class FakeClock:
    """Monotonic seconds that a test moves by hand."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def engine() -> FakeEngine:
    return FakeEngine(model=MODEL, seed=3)


@pytest.fixture
async def engine_client(engine: FakeEngine) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=create_fake_engine(engine))
    async with httpx.AsyncClient(transport=transport, base_url="http://engine.test") as client:
        yield client


@pytest.fixture
def probe_file(tmp_path: Path) -> Path:
    path = tmp_path / "fake-golden.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in GOLDEN) + "\n", encoding="utf-8")
    return path


def canary_spec(probe_file: Path, *kinds: str, interval: str = "5s", **extra: Any) -> CanarySpec:
    """An embedded canary over ``probe_file`` with one probe set per kind."""
    sets = [{"ref": str(probe_file), "kind": k, "interval": interval} for k in kinds]
    return CanarySpec.model_validate({"probeSets": sets, **extra})


async def wait_for(condition: Callable[[], bool], limit: float = 10.0) -> None:
    """Wait on a real deadline (sleeps under ~16 ms return at once on Windows)."""
    deadline = time.monotonic() + limit
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met before the deadline")
        await asyncio.sleep(0.05)
