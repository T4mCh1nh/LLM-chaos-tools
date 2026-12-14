"""Clocks for leases: the system clock in production, a manual clock in tests.

Leases compare timezone-aware UTC datetimes, because the expiry is also reported to clients
(``leaseExpiresAt`` in FCP). A large backwards step of the system clock therefore delays
expiry; this is acceptable in a lab with NTP.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable

__all__ = ["Clock", "ManualClock", "SystemClock"]


@runtime_checkable
class Clock(Protocol):
    """Source of time for the safety layer."""

    def now(self) -> datetime:
        """Return the current time as a timezone-aware UTC datetime."""
        ...

    async def sleep(self, seconds: float) -> None:
        """Wait for ``seconds`` of this clock's time."""
        ...


class SystemClock:
    """The real clock: UTC wall time and ``asyncio.sleep``."""

    def now(self) -> datetime:
        """Return the current UTC time."""
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        """Sleep on the running event loop."""
        await asyncio.sleep(seconds)


class ManualClock:
    """A clock that moves only when told to, for tests without real waiting.

    ``sleep`` advances the clock by the requested time and yields to the event loop once,
    so background loops (``LeaseManager.run``) can be driven deterministically.

    Args:
        start: The initial time. Must be timezone-aware. Defaults to 2027-01-01T00:00:00Z.

    Raises:
        ValueError: If ``start`` is naive.
    """

    DEFAULT_START = datetime(2027, 1, 1, tzinfo=UTC)

    def __init__(self, start: datetime | None = None) -> None:
        start = self.DEFAULT_START if start is None else start
        if start.tzinfo is None:
            raise ValueError("ManualClock needs a timezone-aware start time")
        self._now = start.astimezone(UTC)

    def now(self) -> datetime:
        """Return the current manual time."""
        return self._now

    def advance(self, delta: timedelta) -> None:
        """Move the clock forward.

        Raises:
            ValueError: If ``delta`` is negative: time never goes backwards here.
        """
        if delta < timedelta(0):
            raise ValueError(f"cannot move the clock backwards by {delta}")
        self._now += delta

    async def sleep(self, seconds: float) -> None:
        """Advance by ``seconds`` and let other tasks run once."""
        self.advance(timedelta(seconds=seconds))
        await asyncio.sleep(0)
