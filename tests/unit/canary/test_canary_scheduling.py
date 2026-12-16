"""Scheduler, token budget, signals, threshold detector and nonces (LC-019)."""

from __future__ import annotations

import numpy as np
import pytest

from llm_chaos.canary import Outcome
from llm_chaos.canary.detectors import ThresholdState
from llm_chaos.canary.probes import ALPHABETS, make_nonce
from llm_chaos.canary.scheduler import RecordCycle, TokenBudget, jittered
from llm_chaos.canary.signals import PassRatioWindow
from llm_chaos.spec.canary import ThresholdDetector


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_jitter_stays_within_twenty_percent_and_is_seeded() -> None:
    delays = [jittered(5.0, np.random.default_rng(3)) for _ in range(1)]
    rng = np.random.default_rng(3)
    draws = [jittered(5.0, rng) for _ in range(2000)]
    assert all(4.0 <= d <= 6.0 for d in draws)
    assert min(draws) < 4.1
    assert max(draws) > 5.9
    assert draws[0] == delays[0]
    again = np.random.default_rng(3)
    assert [jittered(5.0, again) for _ in range(2000)] == draws


def test_record_cycle_runs_every_item_once_per_cycle_in_a_seeded_order() -> None:
    items = list("abcdefg")
    cycle = RecordCycle(items, np.random.default_rng(11))
    first = [cycle.next() for _ in range(7)]
    second = [cycle.next() for _ in range(7)]
    assert sorted(first) == items
    assert sorted(second) == items
    assert first != second or first != items  # shuffled
    replay = RecordCycle(items, np.random.default_rng(11))
    assert [replay.next() for _ in range(14)] == first + second
    with pytest.raises(ValueError, match="at least one"):
        RecordCycle([], np.random.default_rng(0))


def test_token_budget_slides_over_one_minute() -> None:
    clock = FakeClock()
    budget = TokenBudget(100, clock)
    assert budget.allows(100)
    budget.spend(60)
    assert budget.spent() == 60
    assert budget.allows(40)
    assert not budget.allows(41)
    clock.now += 30
    budget.spend(40)
    assert not budget.allows(1)
    clock.now += 30.0  # the first spend is now exactly one minute old
    assert budget.spent() == 40
    budget.spend(0)
    assert budget.spent() == 40
    unlimited = TokenBudget(None, clock)
    unlimited.spend(10**9)
    assert unlimited.allows(10**9)


def test_pass_ratio_ignores_errors_and_expires() -> None:
    window = PassRatioWindow(10.0)
    assert window.value(0.0) is None
    window.add(0.0, Outcome.PASS)
    window.add(1.0, Outcome.ERROR)
    window.add(2.0, Outcome.FAIL)
    window.add(3.0, Outcome.PASS)
    assert window.value(3.0) == pytest.approx(2 / 3)
    assert window.value(10.5) == pytest.approx(1 / 2)  # the pass at t=0 left the window
    assert window.value(13.0) is None
    window.add(20.0, Outcome.ERROR)
    assert window.value(20.0) is None
    with pytest.raises(ValueError, match="positive"):
        PassRatioWindow(0)


def _threshold(**fields: object) -> ThresholdState:
    spec = {"name": "d", "kind": "threshold", "signal": "pass_ratio", **fields}
    return ThresholdState(ThresholdDetector.model_validate(spec))


def test_threshold_below_with_for() -> None:
    det = _threshold(params={"below": 0.9}, **{"for": "10s"})
    assert not det.update(1.0, 0.0)
    assert not det.update(0.5, 1.0)  # breached, not yet for 10 s
    assert not det.update(0.5, 10.9)
    assert det.update(0.5, 11.0)
    assert det.fired_at == 11.0
    assert det.update(0.0, 30.0)
    assert det.fired_at == 11.0
    assert not det.update(0.95, 31.0)  # clears at once
    assert det.fired_at is None
    assert not det.update(0.5, 32.0)  # the hold starts again
    assert not det.update(None, 50.0)  # no data clears it too
    assert not det.update(0.5, 51.0)


def test_threshold_above_without_for_fires_at_once() -> None:
    det = _threshold(signal="logprob_drift", params={"above": 3.0})
    assert not det.update(3.0, 0.0)  # the bound itself is not beyond it
    assert det.update(3.5, 1.0)
    assert det.firing
    assert det.breached(4.0)
    assert not det.breached(None)


@pytest.mark.parametrize("alphabet", ["base32", "hex", "alnum"])
def test_nonces_are_seeded_and_use_their_alphabet(alphabet: str) -> None:
    rng = np.random.default_rng(5)
    nonces = [make_nonce(24, alphabet, rng) for _ in range(50)]  # type: ignore[arg-type]
    assert all(len(n) == 24 and set(n) <= set(ALPHABETS[alphabet]) for n in nonces)  # type: ignore[index]
    assert len(set(nonces)) == 50
    replay = np.random.default_rng(5)
    assert [make_nonce(24, alphabet, replay) for _ in range(50)] == nonces  # type: ignore[arg-type]
