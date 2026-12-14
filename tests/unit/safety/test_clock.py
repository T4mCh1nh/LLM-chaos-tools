"""Clocks (LC-013): the manual clock moves only when told to."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from llm_chaos.safety.clock import Clock, ManualClock, SystemClock


def test_both_clocks_satisfy_the_protocol() -> None:
    assert isinstance(SystemClock(), Clock)
    assert isinstance(ManualClock(), Clock)


def test_system_clock_is_timezone_aware_utc() -> None:
    assert SystemClock().now().tzinfo is UTC


async def test_system_clock_sleep_zero_returns() -> None:
    await SystemClock().sleep(0)


def test_manual_clock_starts_at_the_default_or_given_time() -> None:
    plus7 = timezone(timedelta(hours=7))
    start = datetime(2027, 3, 1, 17, 0, tzinfo=plus7)

    assert ManualClock().now() == ManualClock.DEFAULT_START
    assert ManualClock(start).now() == start
    assert ManualClock(start).now().tzinfo is UTC


def test_manual_clock_rejects_a_naive_start() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        ManualClock(datetime(2027, 1, 1))


def test_manual_clock_advances_but_never_goes_back() -> None:
    clock = ManualClock()

    clock.advance(timedelta(seconds=90))

    assert clock.now() == ManualClock.DEFAULT_START + timedelta(seconds=90)
    with pytest.raises(ValueError, match="backwards"):
        clock.advance(timedelta(seconds=-1))


async def test_manual_clock_sleep_advances_time_without_waiting() -> None:
    clock = ManualClock()

    await clock.sleep(3600)

    assert clock.now() == ManualClock.DEFAULT_START + timedelta(hours=1)
