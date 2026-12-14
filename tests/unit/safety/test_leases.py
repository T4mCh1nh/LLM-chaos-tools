"""TTL leases (LC-013): expiry, heartbeat, idempotent recovery and retry, on a manual clock.

No test waits for real time: the ManualClock moves only when a test advances it.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from pydantic import ValidationError

from llm_chaos.safety.clock import ManualClock
from llm_chaos.safety.errors import (
    LeaseError,
    LeaseExpiredError,
    LeaseNotFoundError,
    RecoveryFailedError,
)
from llm_chaos.safety.leases import (
    Lease,
    LeaseManager,
    RecoveryOutcome,
    RecoveryReason,
    effective_ttl,
    heartbeat_interval,
)

S = timedelta(seconds=1)


class Recorder:
    """A recover callback that records its calls and can fail or block on demand."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, RecoveryReason]] = []
        self.failures: dict[str, int] = {}  # fault id -> how many next calls raise
        self.gate: asyncio.Event | None = None  # when set, calls wait for it

    async def __call__(self, lease: Lease, reason: RecoveryReason) -> None:
        self.calls.append((lease.fault_id, reason))
        if self.gate is not None:
            await self.gate.wait()
        if self.failures.get(lease.fault_id, 0) > 0:
            self.failures[lease.fault_id] -= 1
            raise RuntimeError(f"undo of {lease.fault_id} failed")


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
def manager(clock: ManualClock, recorder: Recorder) -> LeaseManager:
    return LeaseManager(recorder, clock=clock)


# --- TTL arithmetic ---


def test_effective_ttl_is_the_minimum_of_requested_and_max() -> None:
    assert effective_ttl(60 * S, 300 * S) == 60 * S
    assert effective_ttl(600 * S, 300 * S) == 300 * S
    assert effective_ttl(600 * S) == 600 * S


@pytest.mark.parametrize(("ttl", "max_ttl"), [(0 * S, None), (-S, None), (S, 0 * S), (S, -S)])
def test_effective_ttl_rejects_non_positive_durations(
    ttl: timedelta, max_ttl: timedelta | None
) -> None:
    with pytest.raises(LeaseError, match="must be positive"):
        effective_ttl(ttl, max_ttl)


def test_heartbeat_interval_is_a_third_of_the_ttl() -> None:
    assert heartbeat_interval(90 * S) == 30 * S
    with pytest.raises(LeaseError):
        heartbeat_interval(0 * S)


def test_lease_model_rejects_naive_times_and_is_frozen(clock: ManualClock) -> None:
    now = clock.now()
    lease = Lease(fault_id="f", ttl=S, granted_at=now, expires_at=now + S)

    with pytest.raises(ValidationError):
        Lease(fault_id="f", ttl=S, granted_at=now.replace(tzinfo=None), expires_at=now + S)
    with pytest.raises(ValidationError):
        lease.renewals = 5  # type: ignore[misc]


# --- Grant and renew ---


def test_grant_starts_the_lease_now(manager: LeaseManager, clock: ManualClock) -> None:
    lease = manager.grant("exp/f/1", 60 * S)

    assert lease.granted_at == clock.now()
    assert lease.expires_at == clock.now() + 60 * S
    assert lease.renewals == 0
    assert manager.get("exp/f/1") == lease
    assert manager.leases() == [lease]


def test_grant_caps_ttl_at_max_ttl_also_on_renewal(manager: LeaseManager) -> None:
    assert manager.grant("f", 600 * S, max_ttl=120 * S).ttl == 120 * S
    assert manager.renew("f", 900 * S).ttl == 120 * S


def test_grant_twice_is_refused(manager: LeaseManager) -> None:
    manager.grant("f", 60 * S)

    with pytest.raises(LeaseError, match="already has a lease"):
        manager.grant("f", 60 * S)


def test_grant_rejects_a_non_positive_ttl(manager: LeaseManager) -> None:
    with pytest.raises(LeaseError):
        manager.grant("f", 0 * S)
    assert manager.get("f") is None


def test_renew_extends_from_now(manager: LeaseManager, clock: ManualClock) -> None:
    manager.grant("f", 60 * S)
    clock.advance(20 * S)

    lease = manager.renew("f")

    assert lease.expires_at == clock.now() + 60 * S
    assert lease.renewals == 1
    assert manager.renew("f", 30 * S).expires_at == clock.now() + 30 * S


def test_renew_unknown_fault_is_not_found(manager: LeaseManager) -> None:
    with pytest.raises(LeaseNotFoundError):
        manager.renew("missing")


@pytest.mark.parametrize("late", [0 * S, S])
def test_expired_lease_cannot_be_revived(
    manager: LeaseManager, clock: ManualClock, late: timedelta
) -> None:
    manager.grant("f", 60 * S)
    clock.advance(60 * S + late)

    with pytest.raises(LeaseExpiredError):
        manager.renew("f")


# --- The dead-man switch ---


async def test_heartbeats_keep_the_fault_until_they_stop(
    manager: LeaseManager, clock: ManualClock, recorder: Recorder
) -> None:
    lease = manager.grant("f", 30 * S)
    for _ in range(20):  # 200 s of heartbeats every ttl / 3
        clock.advance(heartbeat_interval(lease.ttl))
        manager.renew("f")
        assert await manager.reap() == []

    clock.advance(30 * S - S)  # the controller died: no more heartbeats
    assert await manager.reap() == []
    clock.advance(S)
    outcomes = await manager.reap()

    assert outcomes == [RecoveryOutcome(fault_id="f", reason=RecoveryReason.TTL, ok=True)]
    assert recorder.calls == [("f", RecoveryReason.TTL)]
    assert manager.get("f") is None
    assert await manager.reap() == []


async def test_reap_recovers_only_expired_leases(
    manager: LeaseManager, clock: ManualClock, recorder: Recorder
) -> None:
    manager.grant("short", 10 * S)
    manager.grant("long", 60 * S)
    clock.advance(10 * S)

    await manager.reap()

    assert recorder.calls == [("short", RecoveryReason.TTL)]
    assert [lease.fault_id for lease in manager.leases()] == ["long"]


async def test_run_loop_recovers_within_one_poll_interval(clock: ManualClock) -> None:
    start = clock.now()
    stop = asyncio.Event()
    recovered_at = []

    async def recover_then_stop(lease: Lease, reason: RecoveryReason) -> None:
        recovered_at.append(clock.now())
        stop.set()

    loop_manager = LeaseManager(recover_then_stop, clock=clock)
    loop_manager.grant("f", 3 * S)

    await loop_manager.run(stop, poll_interval=S)

    assert recovered_at == [start + 3 * S]
    assert loop_manager.get("f") is None


async def test_run_loop_stops_when_asked_and_validates_interval(manager: LeaseManager) -> None:
    stop = asyncio.Event()
    stop.set()

    await manager.run(stop)
    with pytest.raises(LeaseError, match="poll_interval"):
        await manager.run(stop, poll_interval=0 * S)


# --- Explicit recovery (DELETE) is idempotent ---


async def test_recover_is_idempotent(manager: LeaseManager, recorder: Recorder) -> None:
    lease = manager.grant("f", 60 * S)

    assert await manager.recover("f") == lease
    assert await manager.recover("f") is None
    assert await manager.recover("never-leased") is None
    assert recorder.calls == [("f", RecoveryReason.DELETE)]


async def test_concurrent_recoveries_call_recover_once(
    manager: LeaseManager, recorder: Recorder
) -> None:
    lease = manager.grant("f", 60 * S)
    recorder.gate = asyncio.Event()

    delete = asyncio.create_task(manager.recover("f", RecoveryReason.DELETE))
    panic = asyncio.create_task(manager.recover("f", RecoveryReason.PANIC))
    await asyncio.sleep(0)  # let both callers reach the in-flight attempt
    with pytest.raises(LeaseError, match="being recovered"):
        manager.renew("f")
    recorder.gate.set()

    assert await delete == lease
    assert await panic == lease
    assert recorder.calls == [("f", RecoveryReason.DELETE)]


async def test_reap_does_not_start_a_second_attempt(
    manager: LeaseManager, clock: ManualClock, recorder: Recorder
) -> None:
    manager.grant("f", 10 * S)
    recorder.gate = asyncio.Event()
    delete = asyncio.create_task(manager.recover("f"))
    await asyncio.sleep(0)  # a yield, not a wait: the DELETE attempt is now in flight
    clock.advance(10 * S)

    assert await manager.reap() == []
    recorder.gate.set()
    await delete
    assert recorder.calls == [("f", RecoveryReason.DELETE)]


async def test_cancelled_caller_does_not_abort_the_recovery(
    manager: LeaseManager, recorder: Recorder
) -> None:
    manager.grant("f", 60 * S)
    recorder.gate = asyncio.Event()
    caller = asyncio.create_task(manager.recover("f"))
    await asyncio.sleep(0)

    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    recorder.gate.set()
    await manager.recover("f")  # joins the attempt that is still running

    assert recorder.calls == [("f", RecoveryReason.DELETE)]
    assert manager.get("f") is None


# --- Failures are retried and never block other faults ---


async def test_failed_recovery_keeps_the_lease_and_is_retried(
    manager: LeaseManager, recorder: Recorder
) -> None:
    manager.grant("f", 60 * S)
    recorder.failures["f"] = 2

    with pytest.raises(RecoveryFailedError) as excinfo:
        await manager.recover("f")
    assert excinfo.value.fault_id == "f"
    assert isinstance(excinfo.value.__cause__, RuntimeError)
    assert manager.get("f") is not None
    with pytest.raises(LeaseError, match="being recovered"):
        manager.renew("f")

    # Retried on the next reaps with the original reason, before the lease would expire.
    first = await manager.reap()
    second = await manager.reap()

    assert [o.ok for o in first + second] == [False, True]
    assert {o.reason for o in first + second} == {RecoveryReason.DELETE}
    assert first[0].error is not None
    assert "undo of f failed" in first[0].error
    assert recorder.calls == [("f", RecoveryReason.DELETE)] * 3
    assert manager.get("f") is None


async def test_one_failure_does_not_stop_the_others(
    manager: LeaseManager, clock: ManualClock, recorder: Recorder
) -> None:
    manager.grant("a", 10 * S)
    manager.grant("b", 10 * S)
    recorder.failures["a"] = 1
    clock.advance(10 * S)

    outcomes = await manager.reap()

    assert [(o.fault_id, o.ok) for o in outcomes] == [("a", False), ("b", True)]
    assert [lease.fault_id for lease in manager.leases()] == ["a"]


async def test_cancelled_recovery_is_retried(clock: ManualClock) -> None:
    calls: list[RecoveryReason] = []

    async def cancelled_once(lease: Lease, reason: RecoveryReason) -> None:
        calls.append(reason)
        if len(calls) == 1:
            raise asyncio.CancelledError  # the event loop shut down mid-recovery

    manager = LeaseManager(cancelled_once, clock=clock)
    manager.grant("f", 60 * S)

    with pytest.raises(asyncio.CancelledError):
        await manager.recover("f")
    assert manager.get("f") is not None

    outcomes = await manager.reap()

    assert outcomes == [RecoveryOutcome(fault_id="f", reason=RecoveryReason.DELETE, ok=True)]
    assert calls == [RecoveryReason.DELETE, RecoveryReason.DELETE]
    assert manager.get("f") is None


async def test_reap_reports_a_cancelled_recovery_and_goes_on(
    manager: LeaseManager, clock: ManualClock, recorder: Recorder
) -> None:
    attempts: list[str] = []

    async def cancel_a(lease: Lease, reason: RecoveryReason) -> None:
        attempts.append(lease.fault_id)
        if lease.fault_id == "a" and attempts.count("a") == 1:
            raise asyncio.CancelledError

    cancelling = LeaseManager(cancel_a, clock=clock)
    cancelling.grant("a", 10 * S)
    cancelling.grant("b", 10 * S)
    clock.advance(10 * S)

    outcomes = await cancelling.reap()

    assert [(o.fault_id, o.ok) for o in outcomes] == [("a", False), ("b", True)]
    assert outcomes[0].error == "recovering fault 'a' was cancelled"
    assert [o.ok for o in await cancelling.reap()] == [True]
    assert cancelling.leases() == []


async def test_cancelling_the_reaper_itself_stops_it(clock: ManualClock) -> None:
    started = asyncio.Event()

    async def slow(lease: Lease, reason: RecoveryReason) -> None:
        started.set()
        await asyncio.Event().wait()  # never finishes on its own

    manager = LeaseManager(slow, clock=clock)
    manager.grant("f", S)
    clock.advance(S)
    reaper = asyncio.create_task(manager.reap())
    await started.wait()

    reaper.cancel()

    with pytest.raises(asyncio.CancelledError):
        await reaper
    assert manager.get("f") is not None  # the attempt keeps running; nothing was dropped


async def test_run_loop_survives_a_failing_tick(
    manager: LeaseManager, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = asyncio.Event()
    ticks: list[int] = []

    async def flaky_reap() -> list[RecoveryOutcome]:
        ticks.append(len(ticks))
        if len(ticks) == 1:
            raise RuntimeError("bug in one tick")
        stop.set()
        return []

    monkeypatch.setattr(manager, "reap", flaky_reap)

    await manager.run(stop, poll_interval=S)

    assert ticks == [0, 1]


# --- Panic ---


async def test_recover_all_recovers_every_fault_and_reports_failures(
    manager: LeaseManager, recorder: Recorder
) -> None:
    manager.grant("a", 30 * S)
    manager.grant("b", 60 * S)
    manager.grant("c", 90 * S)
    recorder.failures["b"] = 1

    outcomes = await manager.recover_all()

    assert [(o.fault_id, o.reason, o.ok) for o in outcomes] == [
        ("a", RecoveryReason.PANIC, True),
        ("b", RecoveryReason.PANIC, False),
        ("c", RecoveryReason.PANIC, True),
    ]
    assert [lease.fault_id for lease in manager.leases()] == ["b"]
    assert await manager.recover_all() == [
        RecoveryOutcome(fault_id="b", reason=RecoveryReason.PANIC, ok=True)
    ]
    assert manager.leases() == []
