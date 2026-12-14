"""Bit-flip helpers (LC-011) for fp32, fp16, bf16 and fp8, with exact restoration.

The "property" tests run each invariant over many seeded random arrays instead of pulling in a
property-testing library that is not in the tech stack.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from llm_chaos.errors import FaultError
from llm_chaos.faults.bits import (
    LAYOUTS,
    FloatFormat,
    bit_view,
    choose_indices,
    flip_bits,
    flip_random,
    format_of,
    resolve_bits,
    restore,
)
from llm_chaos.faults.common import BitName

SEEDS = range(25)


def _random_array(fmt: FloatFormat, rng: np.random.Generator, size: int) -> npt.NDArray[Any]:
    """A random array of ``fmt``: native floats for fp32/fp16, raw storage for bf16/fp8."""
    if fmt is FloatFormat.FP32:
        return rng.standard_normal(size).astype(np.float32)
    if fmt is FloatFormat.FP16:
        return rng.standard_normal(size).astype(np.float16)
    if fmt is FloatFormat.BF16:
        # bf16 is the high half of fp32: take it from real float32 values.
        return (rng.standard_normal(size).astype(np.float32).view(np.uint32) >> 16).astype(
            np.uint16
        )
    return rng.integers(0, 256, size=size, dtype=np.uint8)


def _fmt_arg(fmt: FloatFormat) -> FloatFormat | None:
    return None if fmt in (FloatFormat.FP32, FloatFormat.FP16) else fmt


@pytest.mark.parametrize(
    ("fmt", "sign", "msb", "exp", "man"),
    [
        (FloatFormat.FP32, 31, 30, (23, 30), (0, 22)),
        (FloatFormat.FP16, 15, 14, (10, 14), (0, 9)),
        (FloatFormat.BF16, 15, 14, (7, 14), (0, 6)),
        (FloatFormat.FP8_E4M3, 7, 6, (3, 6), (0, 2)),
    ],
)
def test_layouts_match_the_catalog(
    fmt: FloatFormat, sign: int, msb: int, exp: tuple[int, int], man: tuple[int, int]
) -> None:
    layout = LAYOUTS[fmt]
    assert (layout.sign, layout.exponent_msb, layout.exponent, layout.mantissa) == (
        sign,
        msb,
        exp,
        man,
    )
    assert layout.width == np.dtype(layout.storage).itemsize * 8


def test_sign_flip_negates_fp32_and_fp16() -> None:
    for dtype in (np.float32, np.float16):
        data = np.array([1.5, -2.0, 0.0], dtype=dtype)
        flip_bits(data, [0, 1, 2], BitName.SIGN)
        assert data[0] == -1.5
        assert data[1] == 2.0
        assert np.signbit(data[2])  # +0.0 became -0.0


def test_exponent_msb_flip_explodes_a_small_value() -> None:
    data = np.array([1.0], dtype=np.float32)
    flip_bits(data, [0], "exponent_msb")
    assert np.isinf(data[0]) or abs(data[0]) > 1e30


def test_bf16_flip_on_storage() -> None:
    one = np.array([0x3F80], dtype=np.uint16)  # bf16 1.0
    flip_bits(one, [0], BitName.SIGN, fmt="bf16")
    assert one[0] == 0xBF80  # bf16 -1.0


def test_explicit_bit_index() -> None:
    data = np.zeros(1, dtype=np.float32)
    record = flip_bits(data, [0], 0)
    assert data.view(np.uint32)[0] == 1
    assert record.bits.tolist() == [0]


@pytest.mark.parametrize("fmt", list(FloatFormat))
@pytest.mark.parametrize("bit", [*BitName, 0])
def test_flip_changes_exactly_one_bit_and_restore_is_exact(fmt: FloatFormat, bit: object) -> None:
    for seed in SEEDS:
        rng = np.random.default_rng(seed)
        data = _random_array(fmt, rng, 257)
        before = bit_view(data, _fmt_arg(fmt)).copy()
        record = flip_random(data, 17, bit, rng, fmt=_fmt_arg(fmt))  # type: ignore[arg-type]
        after = bit_view(data, _fmt_arg(fmt))
        changed = np.flatnonzero(before != after)
        assert sorted(changed.tolist()) == sorted(record.indices.tolist())
        diff = (before ^ after)[record.indices]
        assert np.all(diff == (np.ones_like(diff) << record.bits.astype(diff.dtype)))
        assert np.all(record.original == before[record.indices])
        restore(data, record)
        assert np.array_equal(bit_view(data, _fmt_arg(fmt)), before)
        restore(data, record)  # idempotent
        assert np.array_equal(bit_view(data, _fmt_arg(fmt)), before)


@pytest.mark.parametrize("fmt", list(FloatFormat))
def test_named_fields_stay_inside_their_bit_range(fmt: FloatFormat) -> None:
    layout = LAYOUTS[fmt]
    rng = np.random.default_rng(0)
    exp = resolve_bits(BitName.EXPONENT, fmt, 500, rng)
    man = resolve_bits(BitName.MANTISSA, fmt, 500, rng)
    anyb = resolve_bits(BitName.RANDOM, fmt, 500, rng)
    assert exp.min() >= layout.exponent[0]
    assert exp.max() <= layout.exponent[1]
    assert man.min() >= layout.mantissa[0]
    assert man.max() <= layout.mantissa[1]
    assert anyb.max() < layout.width
    assert set(np.unique(exp).tolist()) == set(range(layout.exponent[0], layout.exponent[1] + 1))


def test_same_seed_same_flips() -> None:
    a = np.ones(1000, dtype=np.float16)
    b = np.ones(1000, dtype=np.float16)
    ra = flip_random(a, 10, BitName.RANDOM, np.random.default_rng(7))
    rb = flip_random(b, 10, BitName.RANDOM, np.random.default_rng(7))
    assert ra.indices.tolist() == rb.indices.tolist()
    assert ra.bits.tolist() == rb.bits.tolist()
    assert np.array_equal(a.view(np.uint16), b.view(np.uint16))


def test_repeated_index_restores_exactly() -> None:
    data = np.array([3.25], dtype=np.float32)
    before = data.copy()
    record = flip_bits(data, [0, 0, 0], BitName.RANDOM, rng=np.random.default_rng(3))
    restore(data, record)
    assert data.view(np.uint32)[0] == before.view(np.uint32)[0]


def test_works_on_multidimensional_views_of_the_storage() -> None:
    data = np.zeros((4, 8), dtype=np.float32)
    flip_bits(data, [9], BitName.SIGN)
    assert np.signbit(data[1, 1])


def test_nan_payload_is_restored_bit_exactly() -> None:
    data = np.array([0x7FC00123], dtype=np.uint32).view(np.float32)
    record = flip_bits(data, [0], BitName.MANTISSA, rng=np.random.default_rng(1))
    restore(data, record)
    assert data.view(np.uint32)[0] == 0x7FC00123


def test_summary_is_json_friendly() -> None:
    data = np.ones(4, dtype=np.float32)
    summary = flip_bits(data, [1, 2], BitName.SIGN).summary()
    assert summary == {"format": "fp32", "flips": 2, "indices": [1, 2], "bits": [31, 31]}


class TestRejections:
    def test_unknown_dtype_needs_fmt(self) -> None:
        with pytest.raises(FaultError, match="cannot infer"):
            format_of(np.zeros(2, dtype=np.uint16))

    def test_fmt_must_fit_itemsize(self) -> None:
        with pytest.raises(FaultError, match="cannot hold"):
            format_of(np.zeros(2, dtype=np.float32), "bf16")

    def test_non_contiguous_array(self) -> None:
        data = np.zeros((4, 4), dtype=np.float32)[:, 1]
        with pytest.raises(FaultError, match="contiguous"):
            flip_bits(data, [0], BitName.SIGN)

    def test_read_only_array(self) -> None:
        data = np.zeros(4, dtype=np.float32)
        data.flags.writeable = False
        with pytest.raises(FaultError, match="writeable"):
            flip_bits(data, [0], BitName.SIGN)

    @pytest.mark.parametrize("index", [-1, 4])
    def test_index_out_of_range(self, index: int) -> None:
        with pytest.raises(FaultError, match="out of range"):
            flip_bits(np.zeros(4, dtype=np.float32), [index], BitName.SIGN)

    def test_bit_outside_format(self) -> None:
        with pytest.raises(FaultError, match="outside fp16"):
            flip_bits(np.zeros(4, dtype=np.float16), [0], 16)

    def test_bool_is_not_a_bit(self) -> None:
        with pytest.raises(FaultError, match="name or an index"):
            resolve_bits(True, FloatFormat.FP32, 1)

    def test_random_bit_needs_rng(self) -> None:
        with pytest.raises(FaultError, match="rng"):
            flip_bits(np.zeros(4, dtype=np.float32), [0], BitName.MANTISSA)

    @pytest.mark.parametrize("count", [0, 5])
    def test_choose_too_many_or_none(self, count: int) -> None:
        with pytest.raises(FaultError, match="distinct"):
            choose_indices(4, count, np.random.default_rng(0))

    def test_record_must_match_array(self) -> None:
        record = flip_bits(np.zeros(10, dtype=np.float32), [9], BitName.SIGN)
        with pytest.raises(FaultError, match="does not match"):
            restore(np.zeros(4, dtype=np.float32), record)
