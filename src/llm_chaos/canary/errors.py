"""Errors of the canary package."""

from __future__ import annotations

from llm_chaos.errors import LLMChaosError

__all__ = ["CanaryConfigError", "CanaryError", "ProbeRequestError", "ProbeSetError"]


class CanaryError(LLMChaosError):
    """Base class of the canary's errors."""


class ProbeSetError(CanaryError):
    """A probe set file is invalid, or does not match the target it should run against.

    The message names the file and, for a bad record, its line and field.
    """


class CanaryConfigError(CanaryError):
    """The canary configuration asks for something this version cannot run.

    Examples: a probe kind or detector kind whose card is not done yet, a detector whose signal
    no configured probe set produces.
    """


class ProbeRequestError(CanaryError):
    """A probe request got no usable answer: transport error, timeout, non-200 status or a body
    that is not an OpenAI completion. The probe's outcome is ``error``, never ``fail``.

    Attributes:
        status: The HTTP status, or None if no response arrived.
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status
