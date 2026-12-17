"""Errors of the orchestrator."""

from __future__ import annotations

from llm_chaos.errors import LLMChaosError

__all__ = ["OrchestratorError", "PrecheckError", "UnsupportedSpecError"]


class OrchestratorError(LLMChaosError):
    """Base class of the orchestrator's errors."""


class UnsupportedSpecError(OrchestratorError):
    """The spec is valid but asks for something this version cannot run yet.

    The message lists every such feature with the card that brings it.
    """


class PrecheckError(OrchestratorError):
    """PRECHECK failed: an injector is unreachable or cannot execute a requested fault type.

    Nothing was injected.
    """
