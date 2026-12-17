"""Classic monitoring during a run: baselines B1 and B2 of docs/07, and the alert book.

- ``B1-health``: the engine's ``GET /health`` failed 3 times in a row.
- ``B2-error-rate``: the proxy's 5xx share over 1 m is above 5 %.
- ``B2-p99-latency``: the proxy's p99 latency over 1 m is above 2x the steady-state p99.

B2 counts all proxy traffic, canary included. An evaluation without data (an empty or NaN
result, Prometheus unreachable) leaves the alert as it was, the rule the conditions follow.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Literal

from llm_chaos.observability.events import AlertCleared, AlertFired, Event
from llm_chaos.observability.prometheus import PrometheusClient, PrometheusError
from llm_chaos.orchestrator.summary import AlertSummary

__all__ = [
    "B1_HEALTH",
    "B2_ERROR_RATE",
    "B2_P99_LATENCY",
    "ERROR_RATE_QUERY",
    "AlertBook",
    "ClassicMonitor",
    "HealthCheck",
    "p99_query",
]

logger = logging.getLogger(__name__)

HealthCheck = Callable[[str], Awaitable[bool]]
"""``check_health(url) -> bool``; it never raises."""

B1_HEALTH = "B1-health"
B2_ERROR_RATE = "B2-error-rate"
B2_P99_LATENCY = "B2-p99-latency"
HEALTH_FAILURES = 3
ERROR_RATE_LIMIT = 0.05
LATENCY_FACTOR = 2.0
ERROR_RATE_QUERY = (
    'sum(rate(llmchaos_proxy_requests_total{code=~"5.."}[1m]))'
    " / sum(rate(llmchaos_proxy_requests_total[1m]))"
)


def p99_query(window: str = "1m") -> str:
    """The proxy's p99 end-to-end latency, in seconds, over ``window``."""
    return (
        "histogram_quantile(0.99, sum by (le) "
        f"(rate(llmchaos_proxy_latency_seconds_bucket[{window}])))"
    )


class AlertBook:
    """Turns firing readings into alerts: one :class:`AlertSummary` and one event per change.

    Args:
        source: ``canary`` or ``classic``, written into the events.
        alerts: The summary list that receives every firing.
        emit: Where the events go.
        ttd: Seconds from the first injection to a time; None before any injection.
    """

    def __init__(
        self,
        source: Literal["canary", "classic"],
        alerts: list[AlertSummary],
        emit: Callable[[Event], None],
        ttd: Callable[[datetime], float | None],
    ) -> None:
        self.source = source
        self.alerts = alerts
        self._emit = emit
        self._ttd = ttd
        self._open: dict[str, AlertSummary] = {}

    def update(self, detector: str, target: str, firing: bool | None) -> None:
        """Record a reading; None (no data) changes nothing."""
        if firing is None:
            return
        now = datetime.now(UTC)
        if firing and detector not in self._open:
            alert = AlertSummary(
                detector=detector, target=target, fired_at=now, ttd_s=self._ttd(now)
            )
            self._open[detector] = alert
            self.alerts.append(alert)
            self._emit(AlertFired(detector=detector, target=target, source=self.source))
        elif not firing and detector in self._open:
            self._open.pop(detector).cleared_at = now
            self._emit(AlertCleared(detector=detector, target=target, source=self.source))


class ClassicMonitor:
    """Evaluates B1 and B2 at every ``evalInterval``, from STEADY_STATE to the end of VERIFY.

    Args:
        health_url: The engine's health URL (``<engine.baseUrl>/health``).
        check: Runs one health check.
        prometheus: The Prometheus client; None turns B2 off.
        proxy: The proxy's base URL, the target named in B2 alerts; None turns B2 off.
        book: Where the alerts go.
    """

    def __init__(
        self,
        health_url: str,
        check: HealthCheck,
        prometheus: PrometheusClient | None,
        proxy: str | None,
        book: AlertBook,
    ) -> None:
        self.health_url = health_url
        self._check = check
        self._prometheus = prometheus if proxy is not None else None
        self._proxy = proxy or ""
        self._book = book
        self._failures = 0
        self.steady_p99: float | None = None

    @property
    def b2(self) -> bool:
        """Whether B2 is evaluated (the spec names a proxy and a Prometheus)."""
        return self._prometheus is not None

    async def capture_steady_p99(self, window_s: float) -> float | None:
        """Read the p99 over the steady state just ended; the latency rule needs it."""
        if self._prometheus is not None:
            self.steady_p99 = await self._query(p99_query(f"{max(1, round(window_s))}s"))
        if self.steady_p99 is None or self.steady_p99 <= 0:
            self.steady_p99 = None
            if self.b2:
                logger.warning("no steady-state p99: the B2 latency rule is off for this run")
        return self.steady_p99

    async def poll(self) -> None:
        """Run one evaluation of every rule and record the alert changes."""
        healthy, error_rate, p99 = await asyncio.gather(
            self._check(self.health_url),
            self._query(ERROR_RATE_QUERY),
            self._query(p99_query()) if self.steady_p99 is not None else _none(),
        )
        self._failures = 0 if healthy else self._failures + 1
        self._book.update(B1_HEALTH, self.health_url, self._failures >= HEALTH_FAILURES)
        if not self.b2:
            return
        self._book.update(
            B2_ERROR_RATE,
            self._proxy,
            None if error_rate is None else error_rate > ERROR_RATE_LIMIT,
        )
        if self.steady_p99 is not None:
            limit = LATENCY_FACTOR * self.steady_p99
            self._book.update(B2_P99_LATENCY, self._proxy, None if p99 is None else p99 > limit)

    async def _query(self, query: str) -> float | None:
        if self._prometheus is None:
            return None
        try:
            return await self._prometheus.instant(query)
        except PrometheusError as exc:
            logger.warning("baseline query failed", extra={"query": query, "error": str(exc)})
            return None


async def _none() -> None:
    return None
