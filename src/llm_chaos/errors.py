"""Base error type shared by every llm_chaos package.

Every error that llm_chaos raises on purpose subclasses :class:`LLMChaosError`, so callers
(the CLI, FCP servers) can tell our failures from bugs. LC-013 created this module with only
the base class; LC-011 adds the shared subclasses. Like ``llm_chaos`` itself, this module
imports nothing from the other packages (docs/03-architecture.md, "Layering rules").
"""

from __future__ import annotations


class LLMChaosError(Exception):
    """Base class of every error that llm_chaos raises on purpose."""
