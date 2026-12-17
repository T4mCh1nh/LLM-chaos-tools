"""How the orchestrator reaches the outside world: FCP, the canary, Prometheus, health, load.

The orchestrator imports no HTTP library itself (docs/03, "Layering rules"); it goes through
these factories. Tests swap in factories that use in-process transports.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from llm_chaos.canary import CanaryRunner, ProbeResult, fetch_status
from llm_chaos.control import FcpClient
from llm_chaos.observability.health import check_health
from llm_chaos.observability.prometheus import PrometheusClient
from llm_chaos.orchestrator.conditions import StatusReader
from llm_chaos.spec import CanarySpec, LoadSpec

__all__ = ["CanaryFactory", "Connectors", "LoadDriver"]


class CanaryFactory(Protocol):
    """Builds the embedded canary runner."""

    def __call__(
        self,
        canary: CanarySpec,
        *,
        base_url: str,
        model: str,
        seed: int,
        base_dir: Path,
        on_result: Callable[[ProbeResult], None],
    ) -> CanaryRunner: ...


class LoadDriver(Protocol):
    """Generates background load while the context is open (LC-017 plugs in here)."""

    def __call__(
        self, load: LoadSpec, *, base_url: str, seed: int, run_dir: Path
    ) -> AbstractAsyncContextManager[object]: ...


def _canary(
    canary: CanarySpec,
    *,
    base_url: str,
    model: str,
    seed: int,
    base_dir: Path,
    on_result: Callable[[ProbeResult], None],
) -> CanaryRunner:
    return CanaryRunner(
        canary, base_url=base_url, model=model, seed=seed, base_dir=base_dir, on_result=on_result
    )


@dataclass(frozen=True)
class Connectors:
    """How the orchestrator reaches the outside world. Tests swap in in-process transports.

    The orchestrator imports no HTTP library itself (docs/03, "Layering rules"); it goes
    through these factories.
    """

    fcp: Callable[[str, str], FcpClient] = FcpClient
    canary: CanaryFactory = _canary
    prometheus: Callable[[str], PrometheusClient] = PrometheusClient
    canary_status: StatusReader = fetch_status
    health: Callable[[str], Awaitable[bool]] = check_health
