"""The proxy's table of active API fault rules (``ctx.runtime`` of the api.* executors)."""

from __future__ import annotations

import logging

from llm_chaos.faults.api.rules import ApiRule

__all__ = ["RuleTable"]

log = logging.getLogger(__name__)


class RuleTable:
    """Active rules, in injection order.

    Executors change it through FCP and the data path reads :attr:`rules` on every request.
    Both run on the proxy's event loop (the admin server uses an inline dispatcher), so the
    table needs no lock. The data path reads an immutable snapshot, so a request that started
    before a recovery finishes with the rules it saw, except for stalled streams, which a
    recovery releases.
    """

    def __init__(self) -> None:
        self._rules: dict[str, ApiRule] = {}
        self._snapshot: tuple[ApiRule, ...] = ()

    @property
    def rules(self) -> tuple[ApiRule, ...]:
        """The active rules. Empty on the fast path."""
        return self._snapshot

    @property
    def needs_model(self) -> bool:
        """Whether a rule selects on the request body's ``model``."""
        return any(rule.needs_model for rule in self._snapshot)

    def add(self, rule: ApiRule) -> None:
        """Start applying ``rule``."""
        if rule.fault_id in self._rules:
            raise ValueError(f"fault {rule.fault_id!r} already has a rule")
        self._rules[rule.fault_id] = rule
        self._snapshot = tuple(self._rules.values())
        log.info("api rule added", extra={"fault_id": rule.fault_id, "rule": type(rule).__name__})

    def remove(self, fault_id: str) -> None:
        """Stop applying the rule of ``fault_id`` and release what it holds. Idempotent."""
        rule = self._rules.pop(fault_id, None)
        if rule is None:
            return
        self._snapshot = tuple(self._rules.values())
        rule.release()
        log.info("api rule removed", extra={"fault_id": fault_id, "hits": rule.hits})

    def __len__(self) -> int:
        return len(self._snapshot)
