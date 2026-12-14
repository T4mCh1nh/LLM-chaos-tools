"""The ``llmchaos_*`` metrics registry (docs/03-architecture.md, "Metrics").

LC-012 declares the three metrics every injector exposes through FCP. LC-021 adds the others
(proxy, canary, controller) to this module, so every metric name lives in one place.

Each injector process owns its own :class:`prometheus_client.CollectorRegistry`, so tests and
several in-process servers never collide on the global default registry.
"""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    generate_latest,
)

__all__ = ["FAULT_METRIC_NAMES", "FaultMetrics"]

FAULT_METRIC_NAMES = (
    "llmchaos_fault_active",
    "llmchaos_fault_injections_total",
    "llmchaos_fault_recoveries_total",
)


class FaultMetrics:
    """The injector-side fault metrics.

    Args:
        registry: Where to register them. Defaults to a new registry owned by this object.

    Attributes:
        active: ``llmchaos_fault_active{type,name,injector}``: 1 while a fault is active.
        injections: ``llmchaos_fault_injections_total{type,result}``: ok, rejected, failed.
        recoveries: ``llmchaos_fault_recoveries_total{type,reason}``: delete, ttl, panic.
    """

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = CollectorRegistry() if registry is None else registry
        self.active = Gauge(
            "llmchaos_fault_active",
            "1 while the fault is active on this injector, 0 once it is recovered.",
            ["type", "name", "injector"],
            registry=self.registry,
        )
        self.injections = Counter(
            "llmchaos_fault_injections",
            "Inject requests handled, by result (ok, rejected, failed).",
            ["type", "result"],
            registry=self.registry,
        )
        self.recoveries = Counter(
            "llmchaos_fault_recoveries",
            "Faults recovered, by reason (delete, ttl, panic).",
            ["type", "reason"],
            registry=self.registry,
        )

    def render(self) -> tuple[bytes, str]:
        """Return the exposition text and its content type, for ``GET /metrics``."""
        return generate_latest(self.registry), CONTENT_TYPE_LATEST
