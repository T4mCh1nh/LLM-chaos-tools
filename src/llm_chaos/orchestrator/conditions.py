"""Read and judge steady-state hypotheses and abort conditions (docs/06, "steadyState").

Semantics (also in the orchestrator README):

- An evaluation **without data** (no canary verdict in the window, an empty or NaN PromQL
  result, an unreachable Prometheus) is skipped: it neither confirms nor breaks a condition.
- A **hypothesis** holds over a window when every evaluation that had data was true and at
  least one had data; with ``for``, when it has held without a break for the last ``for``.
- An **abort condition** fires once it has been true for ``for`` (at once without ``for``).
"""

from __future__ import annotations

import logging
import operator
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

from llm_chaos.canary import CanaryError, CanaryRunner, CanaryStatus, fetch_status
from llm_chaos.observability.prometheus import PrometheusClient, PrometheusError
from llm_chaos.spec import Condition, Signal

__all__ = [
    "CanarySource",
    "ConditionReader",
    "ConditionTracker",
    "EmbeddedCanary",
    "ExternalCanary",
    "StatusReader",
    "compare",
]

logger = logging.getLogger(__name__)

_OPS: dict[str, Callable[[float, float], bool]] = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
}


def compare(op: str, value: float, bound: float) -> bool:
    """``value <op> bound``."""
    return _OPS[op](value, bound)


class CanarySource(Protocol):
    """Where conditions read canary signals and alerts."""

    async def signal(self, signal: Signal) -> float | None:
        """The signal's current value, or None without data."""

    async def alerts(self) -> dict[str, bool]:
        """Whether each detector fires, by name."""

    @property
    def target(self) -> str:
        """The canary's target label."""


class EmbeddedCanary:
    """Reads a :class:`CanaryRunner` that this process runs."""

    def __init__(self, runner: CanaryRunner) -> None:
        self.runner = runner

    @property
    def target(self) -> str:
        return self.runner.target

    async def signal(self, signal: Signal) -> float | None:
        return self.runner.signal(signal)

    async def alerts(self) -> dict[str, bool]:
        return self.runner.alerts


StatusReader = Callable[[str], Awaitable[CanaryStatus]]
"""Reads ``GET <url>/v1/canary/status``; :func:`llm_chaos.canary.fetch_status` by default."""


class ExternalCanary:
    """Reads a canary service (``mode: external``). An unreachable service means no data."""

    def __init__(self, url: str, fetch: StatusReader = fetch_status) -> None:
        self.url = url
        self._target = url
        self._fetch = fetch

    @property
    def target(self) -> str:
        return self._target

    async def _status(self) -> CanaryStatus | None:
        try:
            status = await self._fetch(self.url)
        except CanaryError as exc:
            logger.warning("canary service unreachable", extra={"error": str(exc)})
            return None
        self._target = status.target
        return status

    async def signal(self, signal: Signal) -> float | None:
        status = await self._status()
        return None if status is None else status.signals.get(signal.value)

    async def alerts(self) -> dict[str, bool]:
        status = await self._status()
        return {} if status is None else {a.detector: a.firing for a in status.alerts}


class ConditionReader:
    """Reads the value a condition compares: a canary signal or a PromQL result.

    Args:
        canary: The canary, if the spec has one.
        prometheus: The Prometheus client, if the spec has one.
    """

    def __init__(self, canary: CanarySource | None, prometheus: PrometheusClient | None) -> None:
        self.canary = canary
        self.prometheus = prometheus

    async def read(self, condition: Condition) -> float | None:
        """The current value, or None without data."""
        if condition.canary is not None:
            return None if self.canary is None else await self.canary.signal(condition.canary)
        if self.prometheus is None or condition.promql is None:
            return None
        try:
            return await self.prometheus.instant(condition.promql)
        except PrometheusError as exc:
            logger.warning(
                "condition query failed; counted as no data",
                extra={"condition": condition.name, "error": str(exc)},
            )
            return None


@dataclass
class ConditionTracker:
    """The state of one condition over the evaluations of a phase.

    Attributes:
        condition: The condition from the spec.
        last: The last value with data.
    """

    condition: Condition
    last: float | None = None
    _seen: bool = False
    _always: bool = True
    _since: float | None = None
    _fresh: bool = field(default=False)

    def observe(self, value: float | None, now: float) -> None:
        """Record one evaluation at ``now`` (monotonic seconds)."""
        self._fresh = value is not None
        if value is None:
            return
        self.last = value
        self._seen = True
        if compare(self.condition.op, value, self.condition.value):
            if self._since is None:
                self._since = now
        else:
            self._always = False
            self._since = None

    def _held_for(self, now: float) -> bool:
        hold = self.condition.for_
        if self._since is None:
            return False
        return hold is None or now - self._since >= hold.total_seconds()

    def window_holds(self, now: float) -> bool:
        """The hypothesis verdict at the end of a steady-state window."""
        if self.condition.for_ is not None:
            return self._held_for(now)
        return self._seen and self._always

    def holds_now(self, now: float) -> bool:
        """True while the condition holds (for ``for`` if set). Used for abort and VERIFY.

        Without ``for``, the last evaluation must have had data and been true.
        """
        if self.condition.for_ is None:
            return self._fresh and self._since is not None
        return self._held_for(now)
