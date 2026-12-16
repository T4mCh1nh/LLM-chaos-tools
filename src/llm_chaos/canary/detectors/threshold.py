"""The ``threshold`` detector: fire while a signal stays beyond a bound for ``for``."""

from __future__ import annotations

from llm_chaos.spec.canary import ThresholdDetector

__all__ = ["ThresholdState"]


class ThresholdState:
    """The running state of one ``threshold`` detector.

    The condition is ``value > above`` or ``value < below``. The detector fires once the
    condition has held at every update for at least ``for`` (at once when ``for`` is unset),
    and clears at the first update where it no longer holds. A missing value (no verdict in
    the window) is not evidence of a failure, so it clears the detector too.

    Args:
        spec: The detector from the experiment spec.
    """

    def __init__(self, spec: ThresholdDetector) -> None:
        self.spec = spec
        self._hold = spec.for_.total_seconds() if spec.for_ is not None else 0.0
        self._since: float | None = None
        self.firing = False
        self.fired_at: float | None = None

    def breached(self, value: float | None) -> bool:
        """Whether ``value`` is beyond the bound."""
        if value is None:
            return False
        params = self.spec.params
        if params.above is not None:
            return value > params.above
        return params.below is not None and value < params.below

    def update(self, value: float | None, now: float) -> bool:
        """Feed the signal's value at ``now`` (seconds, monotonic) and return ``firing``."""
        if not self.breached(value):
            self._since = None
            self.firing = False
            self.fired_at = None
            return False
        if self._since is None:
            self._since = now
        if not self.firing and now - self._since >= self._hold:
            self.firing = True
            self.fired_at = now
        return self.firing
