"""The Prometheus instant-query client (LC-014)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from llm_chaos.observability.prometheus import PrometheusClient, PrometheusError


def _client(body: Any, status: int = 200) -> PrometheusClient:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/query"
        assert request.url.params["query"] == "q"
        return httpx.Response(status, json=body)

    return PrometheusClient("http://prom.test/", transport=httpx.MockTransport(handle))


def _vector(*values: str) -> dict[str, Any]:
    result = [{"metric": {"i": str(i)}, "value": [0, v]} for i, v in enumerate(values)]
    return {"status": "success", "data": {"resultType": "vector", "result": result}}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (_vector("0.25"), 0.25),
        (_vector(), None),
        (_vector("NaN"), None),
        ({"status": "success", "data": {"resultType": "scalar", "result": [0, "3"]}}, 3.0),
    ],
)
async def test_values(body: Any, expected: float | None) -> None:
    client = _client(body)
    assert await client.instant("q") == expected
    await client.aclose()


@pytest.mark.parametrize(
    ("body", "status", "error"),
    [
        (_vector("1", "2"), 200, "returns 2 series"),
        ({"status": "error", "error": "parse error"}, 400, "parse error"),
        ({"status": "success", "data": {"resultType": "matrix", "result": []}}, 200, "unsupported"),
        (
            {"status": "success", "data": {"resultType": "vector", "result": [{"value": [0]}]}},
            200,
            "malformed",
        ),
        ([1, 2], 200, "HTTP 200"),
    ],
)
async def test_errors(body: Any, status: int, error: str) -> None:
    with pytest.raises(PrometheusError, match=error):
        await _client(body, status).instant("q")


async def test_unreachable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = PrometheusClient("http://prom.test", transport=httpx.MockTransport(refuse))
    with pytest.raises(PrometheusError, match="refused"):
        await client.instant("q")
    async with httpx.AsyncClient() as shared:
        reused = PrometheusClient("http://prom.test", client=shared)
        await reused.aclose()  # does not close a client it does not own
        assert not shared.is_closed
