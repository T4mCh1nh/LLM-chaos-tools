"""Base error type and the shared error classes of every llm_chaos package.

Every error that llm_chaos raises on purpose subclasses :class:`LLMChaosError`, so callers
(the CLI, FCP servers) can tell our failures from bugs. LC-013 created this module with only
the base class; LC-011 adds the shared subclasses below. Like ``llm_chaos`` itself, this module
imports nothing from the other packages (docs/03-architecture.md, "Layering rules").

The FCP column says which HTTP status an FCP server answers with (docs/03, "Errors").
"""

from __future__ import annotations

__all__ = [
    "FaultConflictError",
    "FaultError",
    "FaultNotFoundError",
    "FaultRejectedError",
    "FcpError",
    "InjectionFailedError",
    "LLMChaosError",
    "SpecError",
    "UnknownFaultTypeError",
]


class LLMChaosError(Exception):
    """Base class of every error that llm_chaos raises on purpose."""


class FaultError(LLMChaosError):
    """Base class of the errors raised by fault types and their executors."""


class UnknownFaultTypeError(FaultError):
    """No fault type of this name is registered, or this injector cannot execute it (FCP 422).

    Attributes:
        type_name: The fault type that was asked for.
    """

    def __init__(self, type_name: str, message: str | None = None) -> None:
        super().__init__(message or f"unknown fault type {type_name!r}")
        self.type_name = type_name


class FaultRejectedError(FaultError):
    """A fault's pre-checks refused the live target, so nothing was injected (FCP 400).

    Examples: a parameter name that does not exist, a quantized weight, a comm fault without
    eager mode.
    """


class FaultNotFoundError(FaultError):
    """No fault with this id is known to the injector (FCP 404)."""


class FaultConflictError(FaultError):
    """The fault conflicts with the injector's state (FCP 409).

    Examples: an id reused with a different request, a lease renewal for a fault that is no
    longer active.
    """


class InjectionFailedError(FaultError):
    """Applying the fault failed after it started (FCP 500). Recovery has been attempted."""


class SpecError(LLMChaosError):
    """An experiment spec is invalid. The message lists every problem with its field path."""


class FcpError(LLMChaosError):
    """An FCP call failed: the injector answered with an error or could not be reached.

    Attributes:
        status: The HTTP status, or None if no response arrived.
        title: The short problem title (RFC 7807), if the injector sent one.
    """

    def __init__(self, message: str, *, status: int | None = None, title: str | None = None):
        super().__init__(message)
        self.status = status
        self.title = title
