"""Async FCP client used by the orchestrator and the CLI.

Every FCP call is idempotent (``POST /v1/faults`` on its ``id``), so the client retries all of
them when the injector cannot be reached or answers 502, 503 or 504. A 500 is an answer (the
injection failed and was recovered) and is not retried.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from types import TracebackType
from typing import Any, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from llm_chaos.control.schemas import (
    Capabilities,
    FaultRecord,
    Health,
    InjectRequest,
    PanicResult,
    Problem,
)
from llm_chaos.durations import format_duration
from llm_chaos.errors import FcpError
from llm_chaos.safety import InjectorEndpoint, PanicSender, heartbeat_interval

__all__ = ["RETRY_STATUSES", "FcpClient", "panic_sender"]

logger = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({502, 503, 504})

M = TypeVar("M", bound=BaseModel)
Sleep = Callable[[float], Awaitable[None]]
_RECORDS = TypeAdapter(list[FaultRecord])


class FcpClient:
    """A client for one injector's FCP server.

    Args:
        base_url: The injector's FCP base URL, such as ``http://127.0.0.1:9410``.
        token: The bearer token (``LLMCHAOS_FCP_TOKEN``).
        timeout: Per-request timeout in seconds.
        retries: How many times a failed call is retried (0 = no retry).
        backoff: The first retry delay in seconds; it doubles for each retry.
        transport: An httpx transport, for tests (``httpx.ASGITransport(app)``).
        sleep: The wait between retries; tests pass a fake.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: float = 10.0,
        retries: int = 3,
        backoff: float = 0.2,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if retries < 0:
            raise ValueError("retries must be >= 0")
        self.base_url = base_url.rstrip("/")
        self._retries = retries
        self._backoff = backoff
        self._sleep = sleep
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            transport=transport,
        )

    async def __aenter__(self) -> FcpClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying HTTP connections."""
        await self._http.aclose()

    async def healthz(self) -> Health:
        """``GET /v1/healthz``."""
        return Health.model_validate(await self._call("GET", "/v1/healthz"))

    async def capabilities(self) -> Capabilities:
        """``GET /v1/capabilities``."""
        return Capabilities.model_validate(await self._call("GET", "/v1/capabilities"))

    async def inject(self, request: InjectRequest) -> FaultRecord:
        """``POST /v1/faults``. Safe to retry: the server injects at most once per id."""
        body = request.model_dump(mode="json", by_alias=True, exclude_none=True)
        return FaultRecord.model_validate(await self._call("POST", "/v1/faults", json=body))

    async def list_faults(self) -> list[FaultRecord]:
        """``GET /v1/faults``."""
        return _RECORDS.validate_python(await self._call("GET", "/v1/faults"))

    async def get_fault(self, fault_id: str) -> FaultRecord:
        """``GET /v1/faults/{id}``."""
        return FaultRecord.model_validate(await self._call("GET", _fault_path(fault_id)))

    async def renew_lease(self, fault_id: str, ttl: timedelta | None = None) -> FaultRecord:
        """``POST /v1/faults/{id}/lease``: one heartbeat."""
        body = {} if ttl is None else {"ttl": format_duration(ttl)}
        path = _fault_path(fault_id) + "/lease"
        return FaultRecord.model_validate(await self._call("POST", path, json=body))

    async def recover(self, fault_id: str) -> FaultRecord:
        """``DELETE /v1/faults/{id}``. Idempotent."""
        return FaultRecord.model_validate(await self._call("DELETE", _fault_path(fault_id)))

    async def panic(self) -> PanicResult:
        """``POST /v1/panic``: recover everything on this injector now."""
        return PanicResult.model_validate(await self._call("POST", "/v1/panic"))

    async def heartbeat(self, fault_id: str, ttl: timedelta, stop: asyncio.Event) -> None:
        """Renew the lease every ``ttl / 3`` until ``stop`` is set.

        A transient failure is logged and the next beat tries again: the lease still has two
        thirds of its length left. A 404 or 409 means the fault is gone (recovered, expired),
        so the loop ends with that error.

        Raises:
            FcpError: When the injector says the fault can no longer be renewed.
        """
        interval = heartbeat_interval(ttl).total_seconds()
        while not stop.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=interval)
            if stop.is_set():
                return
            try:
                await self.renew_lease(fault_id, ttl)
            except FcpError as exc:
                if exc.status in (404, 409):
                    raise
                logger.warning(
                    "heartbeat failed; retrying at the next beat",
                    extra={"fault_id": fault_id, "error": str(exc)},
                )

    async def _call(self, method: str, path: str, *, json: Any = None) -> Any:
        attempt = 0
        while True:
            try:
                response = await self._http.request(method, path, json=json)
            except httpx.TransportError as exc:
                if attempt >= self._retries:
                    raise FcpError(f"{method} {self.base_url}{path} failed: {exc!r}") from exc
            else:
                if response.status_code not in RETRY_STATUSES or attempt >= self._retries:
                    return _decode(method, self.base_url + path, response)
            delay = self._backoff * (2**attempt)
            attempt += 1
            logger.info(
                "retrying FCP call",
                extra={"method": method, "path": path, "attempt": attempt, "delay": delay},
            )
            await self._sleep(delay)


def _fault_path(fault_id: str) -> str:
    return "/v1/faults/" + quote(fault_id, safe="/:")


def _decode(method: str, url: str, response: httpx.Response) -> Any:
    if response.is_success:
        try:
            return response.json()
        except ValueError as exc:
            raise FcpError(
                f"{method} {url}: response is not JSON", status=response.status_code
            ) from exc
    try:
        problem = Problem.model_validate(response.json())
    except (ValueError, ValidationError):
        raise FcpError(
            f"{method} {url} -> {response.status_code}: {response.text[:200]}",
            status=response.status_code,
        ) from None
    detail = f": {problem.detail}" if problem.detail else ""
    raise FcpError(
        f"{method} {url} -> {response.status_code} {problem.title}{detail}",
        status=response.status_code,
        title=problem.title,
    )


def panic_sender(
    token: str, *, transport: httpx.AsyncBaseTransport | None = None, **kwargs: Any
) -> PanicSender:
    """Return the ``PanicSender`` that ``llm_chaos.safety.run_panic`` fans out with.

    Args:
        token: The bearer token.
        transport: An httpx transport, for tests.
        **kwargs: Passed to :class:`FcpClient` (``timeout``, ``retries``, ...).
    """

    async def send(endpoint: InjectorEndpoint) -> list[str]:
        async with FcpClient(endpoint.url, token, transport=transport, **kwargs) as client:
            result = await client.panic()
        if result.failed:
            raise FcpError(f"panic on {endpoint.name}: recovery failed for {result.failed}")
        return list(result.recovered)

    return send
