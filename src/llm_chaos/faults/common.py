"""Param types shared by several layers (docs/04-fault-catalog.md, "Shared parameter vocabulary").

Pure Pydantic, so the control plane can import it through the ``*/params.py`` modules.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

__all__ = [
    "BitName",
    "BitSpec",
    "LayerSelection",
    "Probability",
    "RankSelection",
    "TargetRequests",
]

Probability = Annotated[float, Field(ge=0.0, le=1.0)]
"""A chance between 0 and 1."""


class BitName(StrEnum):
    """A dtype-aware bit position (docs/04, "Dtype-aware bit positions")."""

    SIGN = "sign"
    EXPONENT_MSB = "exponent_msb"
    EXPONENT = "exponent"  # a random exponent bit
    MANTISSA = "mantissa"  # a random mantissa bit
    RANDOM = "random"  # any bit


BitSpec = BitName | Annotated[int, Field(ge=0, le=31)]
"""A named bit position, or an explicit bit index (checked against the dtype at injection)."""

LayerSelection = Literal["all"] | Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=1)]
"""Decoder layer indices, or ``all``."""

RankSelection = Literal["all"] | Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=1)]
"""Tensor-parallel ranks, or ``all``."""


class TargetRequests(StrEnum):
    """Which requests a model fault may hit: the sampling limit studied by RQ2."""

    ANY = "any"
    CANARY = "canary"
    NON_CANARY = "non_canary"
