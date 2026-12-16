"""Read a running canary service (``spec.canary.mode: external``)."""

from __future__ import annotations

import httpx
from pydantic import ValidationError

from llm_chaos.canary.errors import CanaryError
from llm_chaos.canary.results import CanaryStatus
from llm_chaos.canary.service import STATUS_PATH

__all__ = ["fetch_status"]


async def fetch_status(
    url: str, *, client: httpx.AsyncClient | None = None, request_timeout: float = 5.0
) -> CanaryStatus:
    """``GET <url>/v1/canary/status``.

    Args:
        url: The service's base URL (``spec.canary.url``).
        client: An HTTP client to reuse; a short-lived one by default.
        request_timeout: Seconds before giving up.

    Raises:
        CanaryError: The service did not answer, answered with an error, or sent a body
            that is not a canary status.
    """
    target = url.rstrip("/") + STATUS_PATH
    try:
        if client is None:
            async with httpx.AsyncClient() as own:
                response = await own.get(target, timeout=request_timeout)
        else:
            response = await client.get(target, timeout=request_timeout)
        response.raise_for_status()
        return CanaryStatus.model_validate_json(response.content)
    except httpx.HTTPError as exc:
        raise CanaryError(f"canary service {url}: {exc}") from exc
    except ValidationError as exc:
        raise CanaryError(f"canary service {url}: not a canary status: {exc}") from exc
