"""Inject, heartbeat and recover the faults of one run through FCP, with audit and events."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from llm_chaos.control import FaultRecord, FcpClient
from llm_chaos.errors import FcpError
from llm_chaos.observability.events import Event, FaultInjected, FaultRecovered
from llm_chaos.orchestrator.summary import FaultSummary
from llm_chaos.orchestrator.timeline import PlannedFault
from llm_chaos.safety import AuditLog, AuditLogError, AuditRecord

__all__ = ["FaultDriver", "FaultRun"]

logger = logging.getLogger(__name__)


@dataclass
class FaultRun:
    """One planned fault and what happened to it in this run.

    Attributes:
        attempted: An inject request was sent. From then on RECOVER must DELETE it, even if
            the answer never came (the injector may have applied it).
        done: The injector confirmed the recovery.
    """

    planned: PlannedFault
    summary: FaultSummary
    attempted: bool = False
    done: bool = False
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    heartbeat: asyncio.Task[None] | None = None


class FaultDriver:
    """Talks FCP for every fault of a run.

    Args:
        experiment: The experiment name (audit, inject requests).
        clients: One FCP client per injector URL.
        emit: Receives the run events.
        audit: The shared audit log, or None.
        actor: The audit ``actor``.
    """

    def __init__(
        self,
        experiment: str,
        clients: dict[str, FcpClient],
        emit: Callable[[Event], None],
        audit: AuditLog | None,
        actor: str,
    ) -> None:
        self.experiment = experiment
        self.clients = clients
        self._emit = emit
        self._audit = audit
        self._actor = actor

    async def inject(self, run: FaultRun) -> None:
        """``POST /v1/faults``, then start the lease heartbeat.

        Raises:
            FcpError: The injector refused or failed the fault, or could not be reached.
        """
        p = run.planned
        run.attempted = True
        try:
            record = await self.clients[p.url].inject(p.request(self.experiment))
        except FcpError as exc:
            run.summary.error = str(exc)
            result = "rejected" if exc.status in (400, 403, 422) else "failed"
            await self._audit_record(run, "inject", result, error=str(exc))
            raise
        run.summary.injected_at = record.injected_at or datetime.now(UTC)
        run.summary.recovered = False
        await self._audit_record(run, "inject", "ok")
        self._emit(
            FaultInjected(
                name=p.step.name,
                fault_id=p.fault_id,
                fault_type=p.step.type,
                injector=p.step.injector.value,
                details=record.details,
            )
        )
        run.heartbeat = asyncio.create_task(self._beat(run), name=f"heartbeat:{p.fault_id}")

    async def _beat(self, run: FaultRun) -> None:
        p = run.planned
        try:
            await self.clients[p.url].heartbeat(p.fault_id, p.step.ttl, run.stop)
        except FcpError as exc:
            # 404/409: the injector no longer holds the fault (lease expired, panic).
            logger.warning("fault lease lost", extra={"fault_id": p.fault_id, "error": str(exc)})
            run.summary.error = f"lease lost: {exc}"

    async def stop_heartbeat(self, run: FaultRun) -> None:
        """Stop renewing the lease. Idempotent."""
        run.stop.set()
        if run.heartbeat is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await run.heartbeat
            run.heartbeat = None

    async def recover(self, run: FaultRun) -> None:
        """``DELETE /v1/faults/{id}`` if an inject was sent and not yet recovered.

        Never raises: a failure is recorded in the summary, the events and the audit log, and
        the injector's lease still recovers the fault when it expires.
        """
        await self.stop_heartbeat(run)
        if not run.attempted or run.done:
            return
        p = run.planned
        try:
            record: FaultRecord | None = await self.clients[p.url].recover(p.fault_id)
        except FcpError as exc:
            if exc.status != 404:
                await self._failed_recovery(run, str(exc))
                return
            record = None  # the injector never held it, or already forgot it: nothing to undo
        if record is not None and record.state != "recovered":
            await self._failed_recovery(run, record.error or f"state {record.state}")
            return
        run.done = True
        s = run.summary
        s.recovered = True
        if record is not None:
            s.recovered_at = record.recovered_at or datetime.now(UTC)
            s.recovery_reason = record.recovery_reason
        await self._audit_record(run, "recover", "ok", reason=s.recovery_reason)
        self._emit(
            FaultRecovered(
                name=p.step.name,
                fault_id=p.fault_id,
                fault_type=p.step.type,
                ok=True,
                reason=s.recovery_reason,
            )
        )

    async def _failed_recovery(self, run: FaultRun, error: str) -> None:
        p = run.planned
        run.summary.recovered = False
        run.summary.error = error
        logger.error("fault recovery failed", extra={"fault_id": p.fault_id, "error": error})
        await self._audit_record(run, "recover", "failed", error=error)
        self._emit(
            FaultRecovered(
                name=p.step.name, fault_id=p.fault_id, fault_type=p.step.type, ok=False, error=error
            )
        )

    async def _audit_record(
        self,
        run: FaultRun,
        action: str,
        result: str,
        *,
        reason: str | None = None,
        error: str | None = None,
    ) -> None:
        if self._audit is None:
            return
        p = run.planned
        record = AuditRecord.model_validate(
            {
                "ts": datetime.now(UTC),
                "actor": self._actor,
                "component": "orchestrator",
                "action": action,
                "result": result,
                "faultId": p.fault_id,
                "faultType": p.step.type,
                "target": p.url,
                "experiment": self.experiment,
                "params": p.step.params if action == "inject" else {},
                "seed": p.seed if action == "inject" else None,
                "reason": reason,
                "error": error,
            }
        )
        try:
            await asyncio.to_thread(self._audit.append, record)
        except AuditLogError as exc:
            logger.error("cannot write the audit log", extra={"error": str(exc)})
