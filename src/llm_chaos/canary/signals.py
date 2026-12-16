"""Canary signals computed from probe results (docs/05, "Signals and detectors")."""

from __future__ import annotations

from collections import deque

from llm_chaos.canary.results import Outcome
from llm_chaos.spec import ProbeKind, Signal

__all__ = ["SIGNAL_SOURCES", "PassRatioWindow"]

SIGNAL_SOURCES: dict[Signal, frozenset[ProbeKind]] = {
    Signal.PASS_RATIO: frozenset(
        {ProbeKind.GOLDEN_EXACT, ProbeKind.ECHO_CHECKSUM, ProbeKind.CROSS_REPLICA}
    ),
    Signal.LOGPROB_DRIFT: frozenset({ProbeKind.LOGPROB_FINGERPRINT}),
    Signal.PREFIX_DIVERGENCE: frozenset({ProbeKind.PREFIX_DIFFERENTIAL}),
    Signal.REPLICA_DISAGREEMENT: frozenset({ProbeKind.CROSS_REPLICA}),
}
"""Which probe kinds produce each signal."""


class PassRatioWindow:
    """The share of passing content verdicts over the last ``window`` seconds.

    Only ``pass`` and ``fail`` count. An ``error`` is not a verdict on content, so it neither
    raises nor lowers the ratio (AGENTS.md rule 5).

    Args:
        window: Length of the window in seconds.
    """

    def __init__(self, window: float) -> None:
        if window <= 0:
            raise ValueError("window must be positive")
        self.window = window
        self._verdicts: deque[tuple[float, bool]] = deque()

    def add(self, now: float, outcome: Outcome) -> None:
        """Record one probe outcome at time ``now`` (seconds, monotonic)."""
        if outcome is not Outcome.ERROR:
            self._verdicts.append((now, outcome is Outcome.PASS))
        self._expire(now)

    def value(self, now: float) -> float | None:
        """The ratio at ``now``, or None while the window holds no verdict."""
        self._expire(now)
        if not self._verdicts:
            return None
        return sum(ok for _, ok in self._verdicts) / len(self._verdicts)

    def _expire(self, now: float) -> None:
        while self._verdicts and self._verdicts[0][0] <= now - self.window:
            self._verdicts.popleft()
