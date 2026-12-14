"""Errors raised by the safety layer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_chaos.errors import LLMChaosError

if TYPE_CHECKING:
    from llm_chaos.safety.guard import GuardDecision


class SafetyError(LLMChaosError):
    """Base class of every error raised by ``llm_chaos.safety``."""


class GuardRefusedError(SafetyError):
    """The lab guard refused an action. FCP maps this to 403; the CLI exits with code 3.

    Attributes:
        decision: The refusal, with the reason and the fix.
    """

    def __init__(self, decision: GuardDecision) -> None:
        super().__init__(decision.reason)
        self.decision = decision


class LeaseError(SafetyError):
    """A lease operation is invalid (bad TTL, duplicate grant, lease being recovered)."""


class LeaseNotFoundError(LeaseError):
    """No lease exists for this fault id."""


class LeaseExpiredError(LeaseError):
    """The lease has expired. It cannot be renewed: the fault must be recovered."""


class RecoveryFailedError(SafetyError):
    """The recover callback raised. The lease stays registered and recovery is retried.

    Attributes:
        fault_id: The fault whose recovery failed.
    """

    def __init__(self, fault_id: str, message: str) -> None:
        super().__init__(message)
        self.fault_id = fault_id


class AuditLogError(SafetyError):
    """The audit log cannot be read or written."""


class StateFileError(SafetyError):
    """The state file is corrupt, has an unknown version, or would lose saved state."""


class PanicConfigError(SafetyError):
    """The injector endpoints for panic cannot be built from the configuration."""
