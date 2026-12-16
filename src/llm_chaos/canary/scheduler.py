"""When and which probe runs next, and what the canary may spend (docs/05, "Scheduling").

- Each probe set ticks every ``interval`` ± 20 % (``jittered``), so canaries do not fall
  into step with the engine's batch boundaries.
- Each tick runs **one** record: the next one of a seeded shuffled cycle (``RecordCycle``).
  The cost of a probe set is then one probe per interval whatever its size, and every record
  runs once per cycle.
- ``TokenBudget`` caps the tokens spent over the last minute
  (``budget.maxTokensPerMinute``). A probe that would go over is skipped, not failed.

All randomness comes from a ``numpy.random.Generator`` the caller seeds (AGENTS.md rule 6).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Sequence
from typing import Generic, TypeVar

import numpy as np

__all__ = ["JITTER", "RecordCycle", "TokenBudget", "jittered"]

JITTER = 0.2
"""Relative jitter of the probe interval."""

T = TypeVar("T")


def jittered(interval: float, rng: np.random.Generator) -> float:
    """A delay drawn uniformly from ``[0.8, 1.2] * interval`` seconds."""
    return interval * float(rng.uniform(1.0 - JITTER, 1.0 + JITTER))


class RecordCycle(Generic[T]):
    """Endless iteration over ``items``, in a new seeded shuffle each cycle.

    Args:
        items: At least one item.
        rng: Draws the shuffles.
    """

    def __init__(self, items: Sequence[T], rng: np.random.Generator) -> None:
        if not items:
            raise ValueError("a record cycle needs at least one item")
        self._items = list(items)
        self._rng = rng
        self._order: list[int] = []

    def next(self) -> T:
        """The next item."""
        if not self._order:
            self._order = [int(i) for i in self._rng.permutation(len(self._items))]
        return self._items[self._order.pop(0)]


class TokenBudget:
    """Tokens spent over a sliding minute, against a cap.

    Args:
        per_minute: The cap, or None for no cap.
        clock: Monotonic seconds; injectable for tests.
    """

    WINDOW = 60.0

    def __init__(self, per_minute: int | None, clock: Callable[[], float]) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._spent: deque[tuple[float, int]] = deque()

    def spent(self) -> int:
        """Tokens spent over the last minute."""
        now = self._clock()
        while self._spent and self._spent[0][0] <= now - self.WINDOW:
            self._spent.popleft()
        return sum(tokens for _, tokens in self._spent)

    def allows(self, cost: int) -> bool:
        """Whether spending ``cost`` more tokens now stays within the cap."""
        return self.per_minute is None or self.spent() + cost <= self.per_minute

    def spend(self, tokens: int) -> None:
        """Record ``tokens`` spent now."""
        if tokens > 0:
            self._spent.append((self._clock(), tokens))
