"""A small Prometheus HTTP API client: instant queries for steady-state and abort conditions.

Range queries for the report snapshots (``metrics/*.csv``) come with LC-045.
"""

from __future__ import annotations

import math
from typing import Any

import httpx

from llm_chaos.errors import LLMChaosError

__all__ = ["PrometheusClient", "PrometheusError"]


class PrometheusError(LLMChaosError):
    """A query failed, or its result is not one number."""


class PrometheusClient:
    """Instant queries against one Prometheus server.

    Args:
        url: The server's base URL (``spec.targets.prometheus.url``).
        client: An HTTP client to reuse; the object makes and closes its own by default.
        transport: An httpx transport for the client it makes, for tests.
        request_timeout: Seconds per query.
    """

    def __init__(
        self,
        url: str,
        *,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        request_timeout: float = 5.0,
    ) -> None:
        self.url = url.rstrip("/")
        self._own = client is None
        self._http = client or httpx.AsyncClient(transport=transport)
        self._timeout = request_timeout

    async def aclose(self) -> None:
        """Close the client the object made."""
        if self._own:
            await self._http.aclose()

    async def instant(self, query: str) -> float | None:
        """Evaluate ``query`` now and return its single value.

        Returns:
            The value, or None when the query returns no series or NaN (no data, such as a
            rate over a window without traffic).

        Raises:
            PrometheusError: Prometheus is unreachable or answers with an error, or the query
                returns more than one series (aggregate it, for example with ``sum``).
        """
        try:
            response = await self._http.get(
                f"{self.url}/api/v1/query", params={"query": query}, timeout=self._timeout
            )
            body: Any = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise PrometheusError(f"query {query!r}: {exc}") from exc
        if not isinstance(body, dict) or body.get("status") != "success":
            error = body.get("error") if isinstance(body, dict) else None
            raise PrometheusError(f"query {query!r}: {error or f'HTTP {response.status_code}'}")
        return _value(query, body.get("data") or {})


def _value(query: str, data: dict[str, Any]) -> float | None:
    kind, result = data.get("resultType"), data.get("result")
    if kind == "scalar" and isinstance(result, list):
        sample = result
    elif kind == "vector" and isinstance(result, list):
        if not result:
            return None
        if len(result) > 1:
            raise PrometheusError(
                f"query {query!r} returns {len(result)} series; aggregate it to one"
            )
        sample = result[0].get("value")
    else:
        raise PrometheusError(f"query {query!r}: unsupported result type {kind!r}")
    try:
        value = float(sample[1])
    except (TypeError, IndexError, ValueError) as exc:
        raise PrometheusError(f"query {query!r}: malformed sample {sample!r}") from exc
    return None if math.isnan(value) else value
