"""The canary runner against the fake engine (LC-019)."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from fakes.fake_engine import FakeEngine
from llm_chaos.canary import (
    CanaryConfigError,
    CanaryRunner,
    Outcome,
    ProbeResult,
    ProbeSetError,
)
from llm_chaos.spec import ProbeKind, Signal

from .conftest import MODEL, FakeClock, canary_spec, wait_for

REPO = Path(__file__).resolve().parents[3]
DETECTOR = {"name": "golden-pass", "kind": "threshold", "signal": "pass_ratio"}


def _runner(
    probe_file: Path,
    client: httpx.AsyncClient,
    *kinds: str,
    spec_extra: dict[str, Any] | None = None,
    **kw: Any,
) -> CanaryRunner:
    spec = canary_spec(probe_file, *kinds, **(spec_extra or {}))
    return CanaryRunner(
        spec, base_url="http://engine.test", model=MODEL, seed=7, client=client, **kw
    )


async def test_healthy_engine_passes_every_probe(
    probe_file: Path, engine: FakeEngine, engine_client: httpx.AsyncClient
) -> None:
    results: list[ProbeResult] = []
    runner = _runner(
        probe_file, engine_client, "golden_exact", "echo_checksum", on_result=results.append
    )
    for _ in range(6):
        await runner.run_once(0)
    for _ in range(3):
        await runner.run_once(1)
    assert len(results) == 9
    assert all(r.outcome is Outcome.PASS and r.ok and r.score == 1.0 for r in results)
    assert {r.probe_id for r in results[:6]} == {"sum-numeric", "sum-exact", "sum-regex"}
    assert {r.kind for r in results} == {ProbeKind.GOLDEN_EXACT, ProbeKind.ECHO_CHECKSUM}
    assert runner.signal(Signal.PASS_RATIO) == 1.0
    assert runner.target == "engine.test"
    # Every request is marked as a canary and greedy; a raw prompt uses /v1/completions.
    assert all(r["headers"]["x-llmchaos-canary"] == "1" for r in engine.requests)
    assert all(r["body"]["temperature"] == 0 for r in engine.requests)
    assert {r["path"] for r in engine.requests} == {"/v1/chat/completions", "/v1/completions"}
    # Each echo sends a fresh nonce.
    nonces = [r.details["nonce"] for r in results if r.kind is ProbeKind.ECHO_CHECKSUM]
    assert len(set(nonces)) == 3
    # A result is a canary.jsonl line.
    line = results[0].model_dump_json(by_alias=True)
    assert json.loads(line)["probeSet"] == "fake-golden/golden_exact"
    assert ProbeResult.model_validate_json(line) == results[0]


async def test_corrupt_engine_fails_probes_and_fires_the_alert(
    probe_file: Path, engine: FakeEngine, engine_client: httpx.AsyncClient
) -> None:
    clock = FakeClock()
    detector = {**DETECTOR, "params": {"below": 0.9}, "for": "10s"}
    runner = _runner(
        probe_file,
        engine_client,
        "golden_exact",
        clock=clock,
        spec_extra={"detectors": [detector]},
    )
    await runner.run_once()
    assert runner.signal(Signal.PASS_RATIO) == 1.0
    engine.mode = "corrupt"
    result = await runner.run_once()
    assert result is not None
    assert result.outcome is Outcome.FAIL
    assert not result.ok
    assert result.details["reason"]
    assert runner.signal(Signal.PASS_RATIO) == 0.5
    assert runner.alerts == {"golden-pass": False}  # breached, not yet for 10 s
    clock.now += 10
    await runner.run_once()
    assert runner.alerts == {"golden-pass": True}
    status = runner.status()
    assert status.alerts[0].firing
    assert status.alerts[0].since is not None
    assert status.probe_sets[0].failed == 2
    assert status.probe_sets[0].passed == 1
    body = runner.metrics.render()[0].decode()
    assert 'llmchaos_canary_alert{detector="golden-pass",target="engine.test"} 1.0' in body
    # Back to healthy: the ratio recovers as the window moves on, and the alert clears.
    engine.mode = "healthy"
    clock.now += 61
    await runner.run_once()
    assert runner.signal(Signal.PASS_RATIO) == 1.0
    assert runner.alerts == {"golden-pass": False}


async def test_scheduler_drives_pass_ratio_down_when_the_engine_corrupts(
    probe_file: Path, engine: FakeEngine, engine_client: httpx.AsyncClient
) -> None:
    """The acceptance test: probes on their own schedule see the silent failure."""
    detector = {**DETECTOR, "params": {"below": 0.5}, "for": "200ms"}
    runner = _runner(
        probe_file,
        engine_client,
        "golden_exact",
        "echo_checksum",
        window=timedelta(seconds=1),
        spec_extra={"detectors": [detector], "interval": "50ms"},
    )
    async with runner:
        await wait_for(lambda: sum(s.passed for s in runner.status().probe_sets) >= 6)
        assert runner.signal(Signal.PASS_RATIO) == 1.0
        assert not runner.alerts["golden-pass"]
        engine.mode = "corrupt"  # HTTP 200, normal latency, wrong content
        await wait_for(lambda: runner.alerts["golden-pass"])
        ratio = runner.signal(Signal.PASS_RATIO)
        assert ratio is not None
        assert ratio < 0.5
    assert all(s.errors == 0 for s in runner.status().probe_sets)


async def test_errors_are_not_verdicts(
    probe_file: Path, engine: FakeEngine, engine_client: httpx.AsyncClient
) -> None:
    detector = {**DETECTOR, "params": {"below": 0.9}}
    runner = _runner(
        probe_file, engine_client, "golden_exact", spec_extra={"detectors": [detector]}
    )
    engine.mode = "error"
    engine.error_status = 503
    result = await runner.run_once()
    assert result is not None
    assert result.outcome is Outcome.ERROR
    assert not result.ok
    assert result.details["status"] == 503
    assert runner.signal(Signal.PASS_RATIO) is None
    assert runner.alerts == {"golden-pass": False}
    assert runner.status().probe_sets[0].errors == 1


@pytest.mark.parametrize(
    "transport",
    [
        httpx.MockTransport(lambda request: httpx.Response(200, json={"choices": []})),
        httpx.MockTransport(lambda request: httpx.Response(200, text="not json")),
        httpx.MockTransport(
            lambda request: httpx.Response(200, json={"choices": [{"message": {"content": 5}}]})
        ),
    ],
)
async def test_a_body_that_is_not_a_completion_is_an_error(
    probe_file: Path, transport: httpx.MockTransport
) -> None:
    async with httpx.AsyncClient(transport=transport, base_url="http://engine.test") as client:
        result = await _runner(probe_file, client, "golden_exact").run_once()
    assert result is not None
    assert result.outcome is Outcome.ERROR
    assert result.details["status"] == 200


async def test_a_transport_error_is_an_error(probe_file: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    transport = httpx.MockTransport(refuse)
    async with httpx.AsyncClient(transport=transport, base_url="http://engine.test") as client:
        result = await _runner(probe_file, client, "echo_checksum").run_once()
    assert result is not None
    assert result.outcome is Outcome.ERROR
    assert "ConnectError" in str(result.details["error"])
    assert result.details["status"] is None


async def test_the_token_budget_skips_probes(
    probe_file: Path, engine_client: httpx.AsyncClient
) -> None:
    clock = FakeClock()
    runner = _runner(
        probe_file,
        engine_client,
        "echo_checksum",
        clock=clock,
        spec_extra={"budget": {"maxTokensPerMinute": 45}},
    )
    # An echo is estimated at 44 tokens (47 prompt characters / 4 + 1 + maxTokens 32), and the
    # budget then charges what the engine reports (4 tokens for the fake engine): 4 + 44 > 45.
    assert await runner.run_once() is not None
    assert await runner.run_once() is None
    assert runner.status().probe_sets[0].skipped == 1
    clock.now += 60
    assert await runner.run_once() is not None


async def test_the_example_set_runs_against_the_fake_engine(
    engine_client: httpx.AsyncClient,
) -> None:
    example = REPO / "canary-sets" / "golden-v0.example.jsonl"
    runner = _runner(example, engine_client, "echo_checksum")
    result = await runner.run_once()
    assert result is not None
    assert result.outcome is Outcome.PASS


async def test_the_same_seed_gives_the_same_order_and_nonces(
    probe_file: Path, engine_client: httpx.AsyncClient
) -> None:
    async def run(runner: CanaryRunner) -> list[tuple[str, object]]:
        out: list[tuple[str, object]] = []
        for index in (0, 0, 0, 0, 1, 1):
            result = await runner.run_once(index)
            assert result is not None
            out.append((result.probe_id, result.details.get("nonce")))
        return out

    first = await run(_runner(probe_file, engine_client, "golden_exact", "echo_checksum"))
    again = await run(_runner(probe_file, engine_client, "golden_exact", "echo_checksum"))
    assert first == again
    other = CanaryRunner(
        canary_spec(probe_file, "golden_exact", "echo_checksum"),
        base_url="http://engine.test",
        model=MODEL,
        seed=8,
        client=engine_client,
    )
    assert await run(other) != first


@pytest.mark.parametrize(
    ("extra", "kinds", "error"),
    [
        ({"mode": "external", "url": "http://localhost:9500", "probeSets": []}, (), "external"),
        (
            {"detectors": [{**DETECTOR, "kind": "ewma", "params": {"alpha": 0.3, "below": 0.9}}]},
            ("golden_exact",),
            "LC-035",
        ),
        (
            {"detectors": [{**DETECTOR, "kind": "cusum", "params": {"k": 0.5, "h": 4}}]},
            ("golden_exact",),
            "LC-035",
        ),
        (
            {"detectors": [{**DETECTOR, "signal": "logprob_drift", "params": {"above": 3.0}}]},
            ("golden_exact",),
            "no probe set produces signal logprob_drift",
        ),
        ({}, ("golden_exact", "golden_exact"), "listed twice"),
    ],
)
def test_configurations_this_version_cannot_run_are_refused(
    probe_file: Path,
    engine_client: httpx.AsyncClient,
    extra: dict[str, object],
    kinds: tuple[str, ...],
    error: str,
) -> None:
    with pytest.raises(CanaryConfigError, match=error):
        _runner(probe_file, engine_client, *kinds, spec_extra=extra)


def test_a_set_built_for_another_model_is_refused(
    probe_file: Path, engine_client: httpx.AsyncClient
) -> None:
    probe_file.with_name("fake-golden.meta.json").write_text('{"model": "other"}', "utf-8")
    with pytest.raises(ProbeSetError, match="built for model 'other'"):
        _runner(probe_file, engine_client, "golden_exact")


def test_relative_refs_are_read_from_base_dir(
    probe_file: Path, engine_client: httpx.AsyncClient
) -> None:
    spec = canary_spec(Path(probe_file.name), "golden_exact")
    runner = CanaryRunner(
        spec,
        base_url="http://engine.test",
        model=MODEL,
        seed=1,
        base_dir=probe_file.parent,
        client=engine_client,
        target="engine",
    )
    assert runner.status().target == "engine"
    assert runner.status().signals == {"pass_ratio": None}
