"""Dtype-aware bit flips on numpy arrays, with an exact undo record.

The helpers work on the raw bits of a float array through an unsigned-integer view, so a flip
and its undo never round through floating-point arithmetic: :func:`restore` writes back the
exact original bit patterns, NaN payloads and signed zeros included.

numpy has no bfloat16 or fp8 dtype. Such data is passed as its storage (``uint16`` for bf16,
``uint8`` for fp8 e4m3) together with an explicit :class:`FloatFormat`. The torch adapter in
``faults/model`` (LC-031) views a torch tensor the same way. Pure numpy, no torch.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

from llm_chaos.errors import FaultError
from llm_chaos.faults.common import BitName, BitSpec

__all__ = [
    "LAYOUTS",
    "BitLayout",
    "FlipRecord",
    "FloatFormat",
    "bit_view",
    "choose_indices",
    "flip_bits",
    "flip_random",
    "format_of",
    "resolve_bits",
    "restore",
]

UIntArray = npt.NDArray[np.unsignedinteger[Any]]


class FloatFormat(StrEnum):
    """The floating-point formats the bit helpers understand."""

    FP32 = "fp32"
    FP16 = "fp16"
    BF16 = "bf16"
    FP8_E4M3 = "fp8_e4m3"


@dataclass(frozen=True)
class BitLayout:
    """Bit positions of a float format, counted from the least significant bit.

    Attributes:
        width: Total number of bits.
        sign: Index of the sign bit.
        exponent: ``(low, high)`` indices of the exponent bits, inclusive.
        mantissa: ``(low, high)`` indices of the mantissa bits, inclusive.
        storage: The unsigned dtype that holds one value.
    """

    width: int
    sign: int
    exponent: tuple[int, int]
    mantissa: tuple[int, int]
    storage: type[np.unsignedinteger[Any]]

    @property
    def exponent_msb(self) -> int:
        """The most significant exponent bit, the most damaging one to flip."""
        return self.exponent[1]


# docs/04-fault-catalog.md, "Dtype-aware bit positions"
LAYOUTS: dict[FloatFormat, BitLayout] = {
    FloatFormat.FP32: BitLayout(32, 31, (23, 30), (0, 22), np.uint32),
    FloatFormat.FP16: BitLayout(16, 15, (10, 14), (0, 9), np.uint16),
    FloatFormat.BF16: BitLayout(16, 15, (7, 14), (0, 6), np.uint16),
    FloatFormat.FP8_E4M3: BitLayout(8, 7, (3, 6), (0, 2), np.uint8),
}

_NATIVE: dict[np.dtype[Any], FloatFormat] = {
    np.dtype(np.float32): FloatFormat.FP32,
    np.dtype(np.float16): FloatFormat.FP16,
}


@dataclass(frozen=True)
class FlipRecord:
    """The undo record of one :func:`flip_bits` call.

    Attributes:
        fmt: The float format the bits were read as.
        indices: Flat element indices, in flip order.
        bits: The bit index flipped at each element.
        original: The original raw bits of each element, before any flip of this call.
    """

    fmt: FloatFormat
    indices: npt.NDArray[np.int64]
    bits: npt.NDArray[np.uint8]
    original: UIntArray

    def __len__(self) -> int:
        return int(self.indices.size)

    def summary(self) -> dict[str, object]:
        """Return a JSON-friendly summary for ``FaultRecord.details`` and replay."""
        return {
            "format": str(self.fmt),
            "flips": len(self),
            "indices": [int(i) for i in self.indices],
            "bits": [int(b) for b in self.bits],
        }


def format_of(array: npt.NDArray[Any], fmt: FloatFormat | str | None = None) -> FloatFormat:
    """Return the float format of ``array``: ``fmt`` if given, else from a native float dtype.

    Raises:
        FaultError: If the format cannot be inferred or does not fit the array's item size.
    """
    if fmt is None:
        try:
            return _NATIVE[array.dtype]
        except KeyError:
            raise FaultError(
                f"cannot infer the float format of dtype {array.dtype}; pass fmt "
                "(bf16 and fp8 are passed as their unsigned storage)"
            ) from None
    resolved = FloatFormat(fmt)
    if array.dtype.itemsize * 8 != LAYOUTS[resolved].width:
        raise FaultError(f"dtype {array.dtype} cannot hold {resolved} values")
    return resolved


def bit_view(array: npt.NDArray[Any], fmt: FloatFormat | str | None = None) -> UIntArray:
    """Return a flat unsigned-integer view of ``array`` that shares its memory.

    Raises:
        FaultError: If the array is not C-contiguous or not writeable (a flip would then miss
            the real storage), or its format is unknown.
    """
    resolved = format_of(array, fmt)
    if not array.flags.c_contiguous:
        raise FaultError("bit flips need a C-contiguous array, so that writes reach its storage")
    if not array.flags.writeable:
        raise FaultError("bit flips need a writeable array")
    view: UIntArray = array.reshape(-1).view(LAYOUTS[resolved].storage)
    return view


def resolve_bits(
    spec: BitSpec | str, fmt: FloatFormat, count: int, rng: np.random.Generator | None = None
) -> npt.NDArray[np.uint8]:
    """Turn a bit spec into one bit index per element.

    Named positions ``sign`` and ``exponent_msb`` are fixed. ``exponent``, ``mantissa`` and
    ``random`` draw a bit of that field for each element from ``rng``.

    Raises:
        FaultError: For an index outside the format, or a random spec without ``rng``.
    """
    layout = LAYOUTS[fmt]
    if isinstance(spec, bool):
        raise FaultError(f"bit must be a name or an index, got {spec!r}")
    if isinstance(spec, int):
        if not 0 <= spec < layout.width:
            raise FaultError(f"bit {spec} is outside {fmt} (0..{layout.width - 1})")
        return np.full(count, spec, dtype=np.uint8)
    name = BitName(spec)
    fixed = {BitName.SIGN: layout.sign, BitName.EXPONENT_MSB: layout.exponent_msb}
    if name in fixed:
        return np.full(count, fixed[name], dtype=np.uint8)
    if rng is None:
        raise FaultError(f"bit {name} is random: pass the fault's seeded rng")
    low, high = {
        BitName.EXPONENT: layout.exponent,
        BitName.MANTISSA: layout.mantissa,
        BitName.RANDOM: (0, layout.width - 1),
    }[name]
    return rng.integers(low, high, size=count, endpoint=True, dtype=np.uint8)


def choose_indices(size: int, count: int, rng: np.random.Generator) -> npt.NDArray[np.int64]:
    """Pick ``count`` distinct flat indices out of ``size``, in seeded random order.

    Raises:
        FaultError: If ``count`` is not between 1 and ``size``.
    """
    if not 1 <= count <= size:
        raise FaultError(f"cannot choose {count} distinct elements out of {size}")
    return rng.choice(size, size=count, replace=False).astype(np.int64)


def flip_bits(
    array: npt.NDArray[Any],
    indices: npt.ArrayLike,
    bit: BitSpec | str,
    *,
    fmt: FloatFormat | str | None = None,
    rng: np.random.Generator | None = None,
) -> FlipRecord:
    """XOR one bit in each listed element of ``array``, in place.

    The original bits are captured before anything changes, so :func:`restore` is exact even
    when an index repeats.

    Args:
        array: The data, modified in place. Must be C-contiguous and writeable.
        indices: Flat element indices.
        bit: A named position or an explicit bit index.
        fmt: The float format; inferred for float32 and float16.
        rng: Needed when ``bit`` is ``exponent``, ``mantissa`` or ``random``.

    Raises:
        FaultError: For an index out of range, a bad bit, or an array that cannot be flipped.
    """
    resolved = format_of(array, fmt)
    view = bit_view(array, resolved)
    flat = np.asarray(indices, dtype=np.int64).reshape(-1)
    if np.any((flat < 0) | (flat >= view.size)):
        raise FaultError(f"index out of range for an array of {view.size} elements")
    bits = resolve_bits(bit, resolved, int(flat.size), rng)
    original = view[flat].copy()
    masks = np.left_shift(np.ones(flat.size, dtype=view.dtype), bits.astype(view.dtype))
    np.bitwise_xor.at(view, flat, masks)
    return FlipRecord(fmt=resolved, indices=flat, bits=bits, original=original)


def flip_random(
    array: npt.NDArray[Any],
    count: int,
    bit: BitSpec | str,
    rng: np.random.Generator,
    *,
    fmt: FloatFormat | str | None = None,
) -> FlipRecord:
    """Flip one bit in ``count`` distinct elements chosen with ``rng``."""
    indices = choose_indices(int(array.size), count, rng)
    return flip_bits(array, indices, bit, fmt=fmt, rng=rng)


def restore(array: npt.NDArray[Any], record: FlipRecord) -> None:
    """Write the original bits of ``record`` back into ``array``. Idempotent.

    A repeated index is safe: every copy of it recorded the same value, captured before any flip.

    Raises:
        FaultError: If the array does not match the record.
    """
    view = bit_view(array, record.fmt)
    if np.any(record.indices >= view.size):
        raise FaultError("the flip record does not match this array")
    view[record.indices] = record.original
