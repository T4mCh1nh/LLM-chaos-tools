"""Service mode: a long-running canary behind ``/v1/canary/status`` and ``/metrics`` (port 9500).

``llmchaos canary serve`` will build a runner from a canary spec and serve this app; the
command itself is a follow-up card.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response

from llm_chaos.canary.results import CanaryStatus
from llm_chaos.canary.runner import CanaryRunner

__all__ = ["STATUS_PATH", "create_canary_app"]

STATUS_PATH = "/v1/canary/status"


def create_canary_app(runner: CanaryRunner) -> FastAPI:
    """Build the service app. Its lifespan starts and stops ``runner``.

    Routes:
        ``GET /health``: 200 while the app runs.
        ``GET /v1/canary/status``: :class:`CanaryStatus` (camelCase JSON).
        ``GET /metrics``: the runner's metrics registry.
    """

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with runner:
            yield

    app = FastAPI(title="llm-chaos canary", lifespan=lifespan)
    app.state.runner = runner

    @app.get("/health")
    async def health() -> Response:
        return Response(status_code=200)

    @app.get(STATUS_PATH, response_model=CanaryStatus, response_model_by_alias=True)
    async def status() -> CanaryStatus:
        return runner.status()

    @app.get("/metrics")
    async def metrics() -> Response:
        body, content_type = runner.metrics.render()
        return Response(body, media_type=content_type)

    return app
