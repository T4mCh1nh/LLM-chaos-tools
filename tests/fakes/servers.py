"""Run an ASGI app on a real localhost socket inside the test's event loop.

``httpx.ASGITransport`` buffers whole responses, so streaming behaviour (SSE pacing, a stream
cut or stalled half-way) needs a real server.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from typing import Any

import uvicorn

__all__ = ["serve_app"]


@contextlib.asynccontextmanager
async def serve_app(app: Any, *, start_timeout: float = 10.0) -> AsyncIterator[str]:
    """Serve ``app`` on ``127.0.0.1`` with a free port and yield its base URL."""
    config = uvicorn.Config(
        app, host="127.0.0.1", port=0, log_level="warning", lifespan="on", access_log=False
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    deadline = time.monotonic() + start_timeout
    while not server.started:
        if task.done() or time.monotonic() > deadline:
            server.should_exit = True
            await task
            raise RuntimeError("the test server did not start")
        await asyncio.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, start_timeout)
