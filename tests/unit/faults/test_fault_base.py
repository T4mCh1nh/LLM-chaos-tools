"""Fault base (LC-011): the executor contract, handles, statuses and seeded randomness."""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pytest

from llm_chaos.errors import FaultRejectedError, InjectionFailedError
from llm_chaos.faults.base import (
    Fault,
    FaultContext,
    FaultHandle,
    FaultParams,
    FaultState,
    FaultTypeInfo,
    Injector,
    seeded_rng,
)
from llm_chaos.faults.bits import FlipRecord, flip_random, restore


class FlipParams(FaultParams):
    elements: int = 4
    fail_after: int | None = None


FLIP_INFO = FaultTypeInfo(
    type_name="test.array_flip",
    catalog_id="F-TEST-01",
    params_model=FlipParams,
    injector=Injector.ENGINE,
    summary="Flip bits in an array held by the runtime.",
)


class ArrayFlip(Fault[FlipParams]):
    """A reversible CPU fault that shows the undo-log contract."""

    info = FLIP_INFO

    def validate(self) -> None:
        if self.params.elements > self.ctx.runtime.size:
            raise FaultRejectedError("not enough elements")

    def inject(self, handle: FaultHandle) -> None:
        records: list[FlipRecord] = []
        handle.undo = records  # record the undo log before the first change
        for i in range(self.params.elements):
            if self.params.fail_after is not None and i == self.params.fail_after:
                raise InjectionFailedError("simulated failure half-way")
            records.append(flip_random(self.ctx.runtime, 1, "sign", self.ctx.rng))
        handle.details["flips"] = len(records)

    def recover(self, handle: FaultHandle) -> None:
        for record in reversed(handle.undo or []):
            restore(self.ctx.runtime, record)
        handle.recovered = True


def _make(params: FlipParams, data: np.ndarray, seed: int = 1) -> tuple[ArrayFlip, FaultHandle]:
    ctx = FaultContext(fault_id="f/1", seed=seed, rng=seeded_rng(seed, "f/1"), runtime=data)
    handle = FaultHandle(
        fault_id="f/1", type_name=FLIP_INFO.type_name, created_at=datetime.now(UTC)
    )
    return ArrayFlip(params, ctx), handle


def test_inject_status_recover_round_trip() -> None:
    data = np.arange(1, 9, dtype=np.float32)
    before = data.copy()
    fault, handle = _make(FlipParams(), data)
    fault.validate()
    fault.inject(handle)
    assert fault.status(handle).state is FaultState.ACTIVE
    assert fault.status(handle).details == {"flips": 4}
    assert not np.array_equal(data, before)
    fault.recover(handle)
    fault.recover(handle)  # idempotent
    assert np.array_equal(data.view(np.uint32), before.view(np.uint32))
    assert fault.status(handle).state is FaultState.RECOVERED


def test_recover_after_a_partial_inject() -> None:
    data = np.arange(1, 9, dtype=np.float32)
    before = data.copy()
    fault, handle = _make(FlipParams(fail_after=2), data)
    with pytest.raises(InjectionFailedError):
        fault.inject(handle)
    assert len(handle.undo) == 2
    fault.recover(handle)
    assert np.array_equal(data.view(np.uint32), before.view(np.uint32))


def test_validate_rejects_before_any_change() -> None:
    data = np.ones(2, dtype=np.float32)
    fault, _ = _make(FlipParams(elements=5), data)
    with pytest.raises(FaultRejectedError):
        fault.validate()
    assert np.array_equal(data, np.ones(2, dtype=np.float32))


def test_seeded_rng_is_reproducible_and_differs_per_fault() -> None:
    a = seeded_rng(42, "exp/a/1").integers(0, 1 << 30, 5)
    again = seeded_rng(42, "exp/a/1").integers(0, 1 << 30, 5)
    other_fault = seeded_rng(42, "exp/b/1").integers(0, 1 << 30, 5)
    other_seed = seeded_rng(43, "exp/a/1").integers(0, 1 << 30, 5)
    assert a.tolist() == again.tolist()
    assert a.tolist() != other_fault.tolist()
    assert a.tolist() != other_seed.tolist()


def test_seeded_rng_accepts_negative_and_huge_seeds() -> None:
    seeded_rng(-1, "x").random()
    seeded_rng(1 << 80, "x").random()


def test_info_layer() -> None:
    assert FLIP_INFO.layer == "test"
