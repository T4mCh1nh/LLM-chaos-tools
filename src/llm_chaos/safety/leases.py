"""TTL leases: the dead-man switch that makes every fault temporary.

Every injected fault gets a lease. The orchestrator renews it (heartbeat) every ``ttl / 3``. If
the heartbeats stop, for example because the controller died, the lease expires and
:meth:`LeaseManager.reap` calls the injector's ``recover`` callback with reason ``ttl``.

Rules this module enforces:

- An expired lease cannot be renewed. A late heartbeat never revives a fault.
- Recovery runs at most once at a time per fault. Concurrent callers (a DELETE racing the
  TTL reaper) wait for the same attempt instead of calling ``recover`` twice.
- A recovery keeps running when the caller that started it is cancelled.
- When ``recover`` raises, the lease stays registered and every later :meth:`~LeaseManager.reap`
  retries it. One failure never stops the recovery of other faults.

A ``LeaseManager`` belongs to one asyncio event loop and is not thread-safe.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from llm_chaos.safety.clock import Clock, SystemClock
from llm_chaos.safety.errors import (
    LeaseError,
    LeaseExpiredError,
    LeaseNotFoundError,
    RecoveryFailedError,
)

__all__ = [
    "Lease",
    "LeaseManager",
    "RecoverCallback",
    "RecoveryOutcome",
    "RecoveryReason",
    "effective_ttl",
    "heartbeat_interval",
]

logger = logging.getLogger(__name__)

_ZERO = timedelta(0)


class RecoveryReason(StrEnum):
    """Why a fault was recovered: the ``reason`` label of ``llmchaos_fault_recoveries_total``."""

    DELETE = "delete"
    TTL = "ttl"
    PANIC = "panic"


class Lease(BaseModel):
    """A time-limited permission for one fault to stay active.

    Attributes:
        fault_id: The FCP fault id.
        ttl: The effective lease length, after the ``max_ttl`` cap.
        granted_at: When the lease was granted.
        expires_at: When the fault must be recovered unless the lease is renewed first.
        renewals: How many heartbeats renewed the lease.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    fault_id: str = Field(min_length=1)
    ttl: timedelta
    granted_at: AwareDatetime
    expires_at: AwareDatetime
    renewals: int = Field(default=0, ge=0)

    def is_expired(self, now: datetime) -> bool:
        """Return True once ``now`` has reached ``expires_at``."""
        return now >= self.expires_at


class RecoveryOutcome(BaseModel):
    """The result of one recovery attempt made by ``reap`` or ``recover_all``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fault_id: str
    reason: RecoveryReason
    ok: bool
    error: str | None = None


RecoverCallback = Callable[[Lease, RecoveryReason], Awaitable[None]]
"""The injector's recovery: undo the fault. Must be idempotent (AGENTS.md §8.3)."""


def effective_ttl(requested: timedelta, max_ttl: timedelta | None = None) -> timedelta:
    """Return ``min(requested, max_ttl)``, the lease length the safety README prescribes.

    Args:
        requested: The TTL asked for by the spec or the FCP request.
        max_ttl: The fault type's upper bound, or None for no bound.

    Raises:
        LeaseError: If a duration is zero or negative.
    """
    if requested <= _ZERO:
        raise LeaseError(f"ttl must be positive, got {requested}")
    if max_ttl is None:
        return requested
    if max_ttl <= _ZERO:
        raise LeaseError(f"max_ttl must be positive, got {max_ttl}")
    return min(requested, max_ttl)


def heartbeat_interval(ttl: timedelta) -> timedelta:
    """Return how often a lease of length ``ttl`` should be renewed: ``ttl / 3``.

    Raises:
        LeaseError: If ``ttl`` is zero or negative.
    """
    if ttl <= _ZERO:
        raise LeaseError(f"ttl must be positive, got {ttl}")
    return ttl / 3


@dataclass
class _Entry:
    lease: Lease
    max_ttl: timedelta | None
    # Set while a recovery attempt runs; concurrent callers await the same task.
    task: asyncio.Task[None] | None = None
    # Set after a failed attempt: the reason to retry with. The lease is then no longer active.
    retry_reason: RecoveryReason | None = None
    attempts: int = 0


def _is_due(entry: _Entry, now: datetime) -> bool:
    """Whether ``reap`` must attempt this entry: expired, or a failed attempt to retry."""
    if entry.task is not None:  # an attempt is already running
        return False
    return entry.retry_reason is not None or entry.lease.is_expired(now)


class LeaseManager:
    """Grants, renews and expires leases, and runs recovery when they end.

    Args:
        recover: The injector's recovery callback, called with the lease and the reason.
        clock: The time source. Defaults to the system clock; tests pass a ``ManualClock``.
    """

    def __init__(self, recover: RecoverCallback, *, clock: Clock | None = None) -> None:
        self._recover = recover
        self._clock: Clock = SystemClock() if clock is None else clock
        self._entries: dict[str, _Entry] = {}

    def grant(self, fault_id: str, ttl: timedelta, *, max_ttl: timedelta | None = None) -> Lease:
        """Start a lease for a fault that is about to be injected.

        Args:
            fault_id: The FCP fault id.
            ttl: The requested lease length.
            max_ttl: The fault type's cap. It also applies to every renewal.

        Returns:
            The new lease, with ``ttl = min(ttl, max_ttl)``.

        Raises:
            LeaseError: If the fault already has a lease or a duration is not positive.
        """
        if fault_id in self._entries:
            raise LeaseError(f"fault {fault_id!r} already has a lease")
        effective = effective_ttl(ttl, max_ttl)
        if effective < ttl:
            logger.info(
                "ttl capped by max_ttl",
                extra={"fault_id": fault_id, "ttl": str(ttl), "max_ttl": str(max_ttl)},
            )
        now = self._clock.now()
        lease = Lease(fault_id=fault_id, ttl=effective, granted_at=now, expires_at=now + effective)
        self._entries[fault_id] = _Entry(lease=lease, max_ttl=max_ttl)
        return lease

    def renew(self, fault_id: str, ttl: timedelta | None = None) -> Lease:
        """Extend a lease from now (the heartbeat).

        Args:
            fault_id: The FCP fault id.
            ttl: A new lease length, or None to keep the current one. The cap from
                :meth:`grant` still applies.

        Returns:
            The renewed lease, expiring ``ttl`` after now.

        Raises:
            LeaseNotFoundError: If the fault has no lease.
            LeaseExpiredError: If the lease has already expired.
            LeaseError: If the fault is being recovered or ``ttl`` is not positive.
        """
        entry = self._entries.get(fault_id)
        if entry is None:
            raise LeaseNotFoundError(f"no lease for fault {fault_id!r}")
        if entry.task is not None or entry.retry_reason is not None:
            raise LeaseError(f"fault {fault_id!r} is being recovered; its lease cannot be renewed")
        now = self._clock.now()
        if entry.lease.is_expired(now):
            raise LeaseExpiredError(
                f"lease of fault {fault_id!r} expired at {entry.lease.expires_at.isoformat()}"
            )
        new_ttl = effective_ttl(entry.lease.ttl if ttl is None else ttl, entry.max_ttl)
        entry.lease = Lease(
            fault_id=fault_id,
            ttl=new_ttl,
            granted_at=entry.lease.granted_at,
            expires_at=now + new_ttl,
            renewals=entry.lease.renewals + 1,
        )
        return entry.lease

    def get(self, fault_id: str) -> Lease | None:
        """Return the fault's lease, or None if it has none (never leased, or recovered)."""
        entry = self._entries.get(fault_id)
        return None if entry is None else entry.lease

    def leases(self) -> list[Lease]:
        """Return every lease not yet recovered, soonest expiry first."""
        return [entry.lease for entry in self._sorted_entries()]

    async def recover(
        self, fault_id: str, reason: RecoveryReason = RecoveryReason.DELETE
    ) -> Lease | None:
        """Recover one fault now and end its lease.

        Idempotent: a fault without a lease (already recovered) returns None and the callback
        is not called. A caller that arrives during an attempt waits for that attempt.

        Args:
            fault_id: The FCP fault id.
            reason: Why the fault is recovered.

        Returns:
            The ended lease, or None if the fault had no lease.

        Raises:
            RecoveryFailedError: If the callback raised. The lease stays for retry.
        """
        entry = self._entries.get(fault_id)
        if entry is None:
            return None
        if entry.task is None:
            entry.task = asyncio.create_task(self._attempt(entry, reason))
        # shield: cancelling this caller (a dropped HTTP request) must not stop a recovery
        # halfway; the attempt runs to the end and later callers see its result.
        await asyncio.shield(entry.task)
        return entry.lease

    async def reap(self) -> list[RecoveryOutcome]:
        """Recover every expired lease (reason ``ttl``) and retry every failed recovery.

        Returns:
            One outcome per attempt. A failure is reported, never raised.
        """
        now = self._clock.now()
        due = [entry for entry in self._sorted_entries() if _is_due(entry, now)]
        outcomes = []
        for entry in due:
            reason = entry.retry_reason or RecoveryReason.TTL
            if reason is RecoveryReason.TTL and entry.attempts == 0:
                logger.warning(
                    "lease expired without a heartbeat; recovering",
                    extra={"fault_id": entry.lease.fault_id},
                )
            outcomes.append(await self._outcome(entry.lease.fault_id, reason))
        return outcomes

    async def recover_all(
        self, reason: RecoveryReason = RecoveryReason.PANIC
    ) -> list[RecoveryOutcome]:
        """Recover every leased fault now, expired or not. This is the injector side of panic.

        Returns:
            One outcome per fault. A failure is reported, never raised.
        """
        ids = [entry.lease.fault_id for entry in self._sorted_entries()]
        return [await self._outcome(fault_id, reason) for fault_id in ids]

    async def run(
        self, stop: asyncio.Event, *, poll_interval: timedelta = timedelta(seconds=1)
    ) -> None:
        """Reap leases every ``poll_interval`` until ``stop`` is set (the background task).

        An expired lease is recovered at most ``poll_interval`` after it expires, well inside
        NFR-01 (recovered within TTL + 10 s). The loop survives an error in one tick, because a
        stopped dead-man switch would leave every fault active.

        Raises:
            LeaseError: If ``poll_interval`` is not positive.
        """
        if poll_interval <= _ZERO:
            raise LeaseError(f"poll_interval must be positive, got {poll_interval}")
        while not stop.is_set():
            try:
                await self.reap()
            except Exception:
                logger.exception("lease reaper tick failed; retrying at the next tick")
            await self._clock.sleep(poll_interval.total_seconds())

    def _sorted_entries(self) -> list[_Entry]:
        return sorted(self._entries.values(), key=lambda e: (e.lease.expires_at, e.lease.fault_id))

    async def _outcome(self, fault_id: str, reason: RecoveryReason) -> RecoveryOutcome:
        try:
            await self.recover(fault_id, reason)
        except RecoveryFailedError as exc:
            return RecoveryOutcome(fault_id=fault_id, reason=reason, ok=False, error=str(exc))
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise  # this caller is being cancelled: let it stop
            # Only the recovery attempt was cancelled; it is retried, and the others go on.
            error = f"recovering fault {fault_id!r} was cancelled"
            return RecoveryOutcome(fault_id=fault_id, reason=reason, ok=False, error=error)
        return RecoveryOutcome(fault_id=fault_id, reason=reason, ok=True)

    async def _attempt(self, entry: _Entry, reason: RecoveryReason) -> None:
        fault_id = entry.lease.fault_id
        entry.attempts += 1
        try:
            await self._recover(entry.lease, reason)
        except Exception as exc:
            # Keep the lease: the dead-man switch must retry until the fault is undone.
            entry.retry_reason = reason
            logger.exception(
                "recovery failed; it will be retried",
                extra={"fault_id": fault_id, "reason": str(reason), "attempts": entry.attempts},
            )
            raise RecoveryFailedError(
                fault_id, f"recovering fault {fault_id!r} failed: {exc!r}"
            ) from exc
        except BaseException:
            # Cancelled (event loop shutting down): the fault may still be active, so retry.
            entry.retry_reason = reason
            raise
        else:
            del self._entries[fault_id]
            logger.info(
                "fault recovered",
                extra={"fault_id": fault_id, "reason": str(reason), "attempts": entry.attempts},
            )
        finally:
            entry.task = None
