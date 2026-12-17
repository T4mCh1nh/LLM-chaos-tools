"""The classic health check of baseline B1 (docs/07, "Baselines"): ``GET /health``."""

from __future__ import annotations

import logging

import httpx

__all__ = ["check_health"]

logger = logging.getLogger(__name__)


async def check_health(
    url: str, *, client: httpx.AsyncClient | None = None, request_timeout: float = 2.0
) -> bool:
    """Return True when ``GET url`` answers 2xx within ``request_timeout`` seconds.

    A timeout, a refused connection or any other status is a failed check; it never raises.

    Args:
        url: The full health URL, such as ``http://localhost:8000/health``.
        client: An HTTP client to reuse; a short-lived one is made by default.
        request_timeout: Seconds before the check counts as failed.
    """
    try:
        if client is not None:
            response = await client.get(url, timeout=request_timeout)
        else:
            async with httpx.AsyncClient() as own:
                response = await own.get(url, timeout=request_timeout)
    except httpx.HTTPError as exc:
        logger.debug("health check failed", extra={"url": url, "error": str(exc)})
        return False
    return response.is_success
