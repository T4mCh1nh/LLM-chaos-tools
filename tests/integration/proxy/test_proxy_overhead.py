"""NFR-03: with no active fault the proxy adds ≤ 2 ms p50 and ≤ 5 ms p99 (LC-016).

Marked ``slow`` and left out of ``make test``: timing on a shared CI runner is noise. Run it with
``make test-slow`` on the Linux lab box and record the printed figures in the report.

The fake engine and the proxy run on their own event loop in a second thread, so the client's
loop does not queue behind them; they still share the GIL with it, so the figure is an upper
bound of the proxy's own cost.

Skipped on Windows: the proxy is an injector and runs on Linux (NFR-05). On Windows httpcore
retries a failed ``import sniffio`` on every request (four sys.path scans, ~4 ms there, a few
microseconds on Linux), which would dominate the measurement.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import threading
import time
from collections.abc import Iterator

import httpx
import numpy as np
import pytest

from fakes.fake_engine import create_fake_engine
from fakes.servers import serve_app
from llm_chaos.proxy import ProxyConfig, build_proxy

from .conftest import CHAT, chat_args

WARMUP = 100
SAMPLES = 1000

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="NFR-03 is measured on Linux (NFR-05)"),
]


@contextlib.contextmanager
def _servers_in_thread() -> Iterator[tuple[str, str]]:
    """Run the fake engine and the proxy on a second event loop; yield their URLs."""
    ready = threading.Event()
    stop = threading.Event()
    urls: list[str] = []

    async def main() -> None:
        async with serve_app(create_fake_engine()) as engine_url:
            proxy = build_proxy(ProxyConfig(upstream=engine_url, token="t"))
            async with serve_app(proxy.data) as proxy_url:
                urls.extend([engine_url, proxy_url])
                ready.set()
                await asyncio.to_thread(stop.wait)

    thread = threading.Thread(target=asyncio.run, args=(main(),), daemon=True)
    thread.start()
    try:
        if not ready.wait(timeout=30):
            raise RuntimeError("the servers did not start")
        yield urls[0], urls[1]
    finally:
        stop.set()
        thread.join(timeout=30)


async def _timed(http: httpx.AsyncClient, base: str) -> float:
    started = time.perf_counter()
    response = await http.post(base + CHAT, **chat_args("Repeat exactly: a b c d"))
    elapsed = time.perf_counter() - started
    assert response.status_code == 200
    return elapsed


async def test_added_latency_meets_nfr03(capsys: pytest.CaptureFixture[str]) -> None:
    with _servers_in_thread() as (engine_url, proxy_url):
        async with httpx.AsyncClient(trust_env=False) as http:
            for _ in range(WARMUP):
                await _timed(http, engine_url)
                await _timed(http, proxy_url)
            direct, proxied = [], []
            for _ in range(SAMPLES):  # interleaved, so drift hits both sides alike
                direct.append(await _timed(http, engine_url))
                proxied.append(await _timed(http, proxy_url))
    d50, d99 = np.percentile(direct, [50, 99]) * 1000
    p50, p99 = np.percentile(proxied, [50, 99]) * 1000
    with capsys.disabled():
        print(
            f"\nproxy overhead over {SAMPLES} requests: p50 {p50 - d50:+.2f} ms "
            f"(direct {d50:.2f}, proxied {p50:.2f}), p99 {p99 - d99:+.2f} ms "
            f"(direct {d99:.2f}, proxied {p99:.2f})"
        )
    assert p50 - d50 <= 2.0
    assert p99 - d99 <= 5.0
