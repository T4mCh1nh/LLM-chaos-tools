"""The ``llmchaos_*`` metrics registry (docs/03-architecture.md, "Metrics").

LC-012 declares the three metrics every injector exposes through FCP, LC-016 the proxy's two,
LC-019 the canary's six. LC-021 adds the others (controller, engine plugin) to this module, so
every metric name lives in one place.

Each injector process owns its own :class:`prometheus_client.CollectorRegistry`, so tests and
several in-process servers never collide on the global default registry.
"""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

__all__ = [
    "CANARY_METRIC_NAMES",
    "FAULT_METRIC_NAMES",
    "PROXY_METRIC_NAMES",
    "CanaryMetrics",
    "FaultMetrics",
    "ProxyMetrics",
    "render",
]

FAULT_METRIC_NAMES = (
    "llmchaos_fault_active",
    "llmchaos_fault_injections_total",
    "llmchaos_fault_recoveries_total",
)


PROXY_METRIC_NAMES = (
    "llmchaos_proxy_requests_total",
    "llmchaos_proxy_latency_seconds",
)

CANARY_METRIC_NAMES = (
    "llmchaos_canary_probe_total",
    "llmchaos_canary_pass_ratio",
    "llmchaos_canary_logprob_drift",
    "llmchaos_canary_prefix_divergence",
    "llmchaos_canary_alert",
    "llmchaos_canary_latency_seconds",
)

# Proxy latency buckets: from the ~1 ms proxy overhead up to long generations.
_LATENCY_BUCKETS = (
    0.001,
    0.0025,
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
    60.0,
)


def render(registry: CollectorRegistry) -> tuple[bytes, str]:
    """Return the exposition text of ``registry`` and its content type."""
    return generate_latest(registry), CONTENT_TYPE_LATEST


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
        """Return the exposition text and its content type, for ``GET /metrics``.

        Everything in the registry is rendered, so an injector that registers its own metrics
        (the proxy) on the same registry exposes them through FCP's ``/metrics`` too.
        """
        return render(self.registry)


class ProxyMetrics:
    """The gateway proxy's classic health metrics.

    Args:
        registry: Where to register them; the proxy shares one with its ``FaultMetrics``.

    Attributes:
        requests: ``llmchaos_proxy_requests_total{route,code,canary}``.
        latency: ``llmchaos_proxy_latency_seconds{route}``: request start to last byte sent.
    """

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = CollectorRegistry() if registry is None else registry
        self.requests = Counter(
            "llmchaos_proxy_requests",
            "Requests answered by the proxy, by route, status code and canary flag.",
            ["route", "code", "canary"],
            registry=self.registry,
        )
        self.latency = Histogram(
            "llmchaos_proxy_latency_seconds",
            "Time from request start to the last byte sent to the client.",
            ["route"],
            buckets=_LATENCY_BUCKETS,
            registry=self.registry,
        )

    def observe(self, route: str, code: int, canary: bool, seconds: float) -> None:
        """Record one finished request."""
        self.requests.labels(route, str(code), "true" if canary else "false").inc()
        self.latency.labels(route).observe(seconds)


class CanaryMetrics:
    """The canary's content metrics ("Canary truth" on the dashboard).

    ``logprob_drift`` and ``prefix_divergence`` are declared here so every name lives in one
    place; the probes that set them come with LC-020 and LC-034.

    Args:
        registry: Where to register them. Defaults to a new registry owned by this object.

    Attributes:
        probes: ``llmchaos_canary_probe_total{probe_set,kind,target,outcome}``: pass, fail, error.
        pass_ratio: ``llmchaos_canary_pass_ratio{probe_set,target}``: content verdicts that passed
            over the sliding window. NaN while the window holds no verdict.
        logprob_drift: ``llmchaos_canary_logprob_drift{probe_set,target}``.
        prefix_divergence: ``llmchaos_canary_prefix_divergence{prefix,target}``.
        alert: ``llmchaos_canary_alert{detector,target}``: 1 while the detector fires.
        latency: ``llmchaos_canary_latency_seconds{kind}``: probe request time. Recorded for
            the canary's own overhead (RQ3); verdicts never read it (AGENTS.md rule 5).
    """

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = CollectorRegistry() if registry is None else registry
        self.probes = Counter(
            "llmchaos_canary_probe",
            "Canary probes run, by outcome (pass, fail, error).",
            ["probe_set", "kind", "target", "outcome"],
            registry=self.registry,
        )
        self.pass_ratio = Gauge(
            "llmchaos_canary_pass_ratio",
            "Share of content verdicts that passed over the sliding window.",
            ["probe_set", "target"],
            registry=self.registry,
        )
        self.logprob_drift = Gauge(
            "llmchaos_canary_logprob_drift",
            "Normalised distance of the prompt logprobs to the calibrated baseline.",
            ["probe_set", "target"],
            registry=self.registry,
        )
        self.prefix_divergence = Gauge(
            "llmchaos_canary_prefix_divergence",
            "Share of hot-prefix probes whose cached and fresh answers differ.",
            ["prefix", "target"],
            registry=self.registry,
        )
        self.alert = Gauge(
            "llmchaos_canary_alert",
            "1 while the canary detector fires, else 0.",
            ["detector", "target"],
            registry=self.registry,
        )
        self.latency = Histogram(
            "llmchaos_canary_latency_seconds",
            "Time of one canary probe request.",
            ["kind"],
            buckets=_LATENCY_BUCKETS,
            registry=self.registry,
        )

    def render(self) -> tuple[bytes, str]:
        """Return the exposition text and its content type, for ``GET /metrics``."""
        return render(self.registry)
