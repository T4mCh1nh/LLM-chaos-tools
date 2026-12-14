"""Executors of api.latency, api.error and api.stream_cut (LC-016).

They run inside the gateway proxy. ``inject`` adds a rule to the proxy's rule table and
``recover`` removes it, so recovery is exact and idempotent, and nothing outlives the lease.
"""

from __future__ import annotations

from abc import abstractmethod
from typing import ClassVar, Generic, TypeVar

from pydantic import JsonValue

from llm_chaos.errors import FaultRejectedError
from llm_chaos.faults.api.params import (
    ERROR_INFO,
    LATENCY_INFO,
    STREAM_CUT_INFO,
    ApiErrorParams,
    ApiLatencyParams,
    ApiSelectorParams,
    StreamCutParams,
)
from llm_chaos.faults.api.rules import ApiRule, ApiRuleTable, ErrorRule, LatencyRule, StreamCutRule
from llm_chaos.faults.base import Fault, FaultHandle, FaultTypeInfo

__all__ = ["ApiError", "ApiLatency", "ApiStreamCut"]

P = TypeVar("P", bound=ApiSelectorParams)


class _ApiFault(Fault[P], Generic[P]):
    info: ClassVar[FaultTypeInfo]

    def _table(self) -> ApiRuleTable:
        runtime = self.ctx.runtime
        if not isinstance(runtime, ApiRuleTable):
            raise FaultRejectedError(f"{self.info.type_name} runs only inside the gateway proxy")
        return runtime

    @abstractmethod
    def _rule(self) -> ApiRule:
        """Build the rule this fault adds to the proxy."""

    def validate(self) -> None:
        """Refuse to run outside the proxy."""
        self._table()

    def inject(self, handle: FaultHandle) -> None:
        """Add the rule. The undo log is the fault id, recorded before the change."""
        table = self._table()
        rule = self._rule()
        handle.undo = self.ctx.fault_id
        table.add(rule)
        handle.details = {"selector": _selector_details(self.params)}

    def recover(self, handle: FaultHandle) -> None:
        """Remove the rule. Idempotent, and a no-op if ``inject`` never added it."""
        if handle.undo is not None:
            self._table().remove(handle.undo)
        handle.recovered = True


def _selector_details(params: ApiSelectorParams) -> dict[str, JsonValue]:
    return {
        "probability": params.probability,
        "path": params.path,
        "model": params.model,
        "excludeCanary": params.exclude_canary,
    }


class ApiLatency(_ApiFault[ApiLatencyParams]):
    """F-API-01 ``api.latency``."""

    info = LATENCY_INFO

    def _rule(self) -> ApiRule:
        return LatencyRule(self.ctx.fault_id, self.params, self.ctx.rng, params=self.params)


class ApiError(_ApiFault[ApiErrorParams]):
    """F-API-02 ``api.error``."""

    info = ERROR_INFO

    def _rule(self) -> ApiRule:
        return ErrorRule(self.ctx.fault_id, self.params, self.ctx.rng, params=self.params)


class ApiStreamCut(_ApiFault[StreamCutParams]):
    """F-API-03 ``api.stream_cut``."""

    info = STREAM_CUT_INFO

    def _rule(self) -> ApiRule:
        return StreamCutRule(self.ctx.fault_id, self.params, self.ctx.rng, params=self.params)
