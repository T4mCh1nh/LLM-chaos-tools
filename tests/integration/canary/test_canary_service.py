"""Service mode: the canary app on a real socket, read with ``fetch_status`` (LC-019)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from fakes.fake_engine import FakeEngine
from fakes.servers import serve_app
from llm_chaos.canary import CanaryError, CanaryRunner, create_canary_app, fetch_status

from .conftest import MODEL, canary_spec, wait_for


async def test_service_runs_the_runner_and_serves_status_and_metrics(
    probe_file: Path, engine: FakeEngine, engine_client: httpx.AsyncClient
) -> None:
    detector = {"name": "golden-pass", "kind": "threshold", "signal": "pass_ratio"}
    spec = canary_spec(
        probe_file,
        "golden_exact",
        interval="50ms",
        detectors=[{**detector, "params": {"below": 0.9}}],
    )
    runner = CanaryRunner(
        spec, base_url="http://engine.test", model=MODEL, seed=1, client=engine_client
    )
    app = create_canary_app(runner)
    async with serve_app(app) as url, httpx.AsyncClient(base_url=url) as http:
        assert (await http.get("/health")).status_code == 200
        await wait_for(lambda: runner.status().probe_sets[0].passed >= 2)
        raw = (await http.get("/v1/canary/status")).json()
        assert raw["target"] == "engine.test"
        assert raw["signals"] == {"pass_ratio": 1.0}
        assert raw["probeSets"][0]["probeSet"] == "fake-golden/golden_exact"
        assert raw["alerts"] == [
            {"detector": "golden-pass", "signal": "pass_ratio", "firing": False, "since": None}
        ]
        status = await fetch_status(url)
        assert status.signals["pass_ratio"] == 1.0
        metrics = await http.get("/metrics")
        assert metrics.headers["content-type"].startswith("text/plain")
        assert "llmchaos_canary_pass_ratio" in metrics.text
        assert 'outcome="pass"' in metrics.text
        engine.mode = "corrupt"
        await wait_for(lambda: runner.alerts["golden-pass"])
        status = await fetch_status(url, client=http)
        assert status.alerts[0].firing
        assert runner.running
    assert not runner.running  # the lifespan stopped the runner


async def test_fetch_status_errors() -> None:
    unreachable = httpx.MockTransport(
        lambda request: (_ for _ in ()).throw(httpx.ConnectError("refused", request=request))
    )
    async with httpx.AsyncClient(transport=unreachable) as client:
        with pytest.raises(CanaryError, match="refused"):
            await fetch_status("http://127.0.0.1:9500", client=client)
    not_found = httpx.MockTransport(lambda request: httpx.Response(404))
    async with httpx.AsyncClient(transport=not_found) as client:
        with pytest.raises(CanaryError, match="404"):
            await fetch_status("http://127.0.0.1:9500/", client=client)
    wrong = httpx.MockTransport(lambda request: httpx.Response(200, json={"target": 1}))
    async with httpx.AsyncClient(transport=wrong) as client:
        with pytest.raises(CanaryError, match="not a canary status"):
            await fetch_status("http://127.0.0.1:9500", client=client)
