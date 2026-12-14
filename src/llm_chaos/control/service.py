"""The injector side of FCP, without HTTP: the fault table, leases, guard, audit and metrics.

:class:`FcpService` implements the semantics of docs/03 ("Fault Control Protocol"); the
FastAPI app in ``app.py`` only maps it to routes and problem responses. Every injector (proxy,
node agent, engine plugin) uses it by plugging in its executors.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import NoReturn

from pydantic import JsonValue, ValidationError

from llm_chaos.control.dispatch import Dispatcher, ThreadDispatcher
from llm_chaos.control.schemas import Capabilities, FaultRecord, Health, InjectRequest, PanicResult
from llm_chaos.errors import (
    FaultConflictError,
    FaultNotFoundError,
    FaultRejectedError,
    InjectionFailedError,
    UnknownFaultTypeError,
)
from llm_chaos.faults.base import (
    Fault,
    FaultContext,
    FaultHandle,
    FaultParams,
    FaultState,
    seeded_rng,
)
from llm_chaos.observability.metrics import FaultMetrics
from llm_chaos.safety import (
    AuditAction,
    AuditLog,
    AuditRecord,
    AuditResult,
    Clock,
    GuardRefusedError,
    LabGuard,
    Lease,
    LeaseError,
    LeaseManager,
    RecoveryFailedError,
    RecoveryReason,
    SystemClock,
    default_actor,
)

__all__ = ["FcpServerConfig", "FcpService"]

logger = logging.getLogger(__name__)

FaultClass = type[Fault[FaultParams]]


@dataclass(frozen=True)
class FcpServerConfig:
    """Identity and settings of one FCP server.

    Attributes:
        injector: The component name: ``proxy``, ``node-agent`` or ``engine-plugin``.
        version: The injector version, reported by ``/v1/healthz``.
        token: The bearer token (``LLMCHAOS_FCP_TOKEN``). Must not be empty.
        guard_target: The host this injector acts on; the lab guard checks it on every inject.
        rank: The worker rank, for the engine plugin.
        features: Extra capabilities reported by ``/v1/capabilities`` (``cudaGraphs``, ...).
        lease_poll_interval: How often the dead-man loop reaps expired leases.
        actor: The audit actor. Defaults to ``user@host``.
    """

    injector: str
    version: str
    token: str
    guard_target: str
    rank: int | None = None
    features: Mapping[str, bool] = field(default_factory=dict)
    lease_poll_interval: timedelta = timedelta(seconds=1)
    actor: str = field(default_factory=default_actor)

    def __post_init__(self) -> None:
        if not self.token.strip():
            raise ValueError("an FCP server needs a non-empty token (LLMCHAOS_FCP_TOKEN)")


@dataclass
class _Entry:
    request: InjectRequest
    fault: Fault[FaultParams]
    handle: FaultHandle
    record: FaultRecord
    # Set once inject() has returned or raised. Recovery waits for it, so it never runs
    # concurrently with an injection that is still applying.
    settled: asyncio.Event = field(default_factory=asyncio.Event)


class FcpService:
    """The fault table of one injector, with leases (dead-man switch), guard, audit, metrics.

    Args:
        config: Identity and settings.
        executors: The fault classes this injector executes.
        guard: The lab guard. Defaults to one built from the environment.
        clock: Time source; tests pass a ``ManualClock``.
        dispatcher: Where executor calls run. Defaults to a worker thread.
        audit: Where inject, recover and panic are recorded, if anywhere.
        metrics: The fault metrics. Defaults to a fresh registry.
        runtime: Passed to every executor as ``FaultContext.runtime``.

    A service belongs to one event loop.
    """

    def __init__(
        self,
        config: FcpServerConfig,
        executors: Sequence[FaultClass],
        *,
        guard: LabGuard | None = None,
        clock: Clock | None = None,
        dispatcher: Dispatcher | None = None,
        audit: AuditLog | None = None,
        metrics: FaultMetrics | None = None,
        runtime: object = None,
    ) -> None:
        self.config = config
        self._executors: dict[str, FaultClass] = {}
        for cls in executors:
            name = cls.info.type_name
            if name in self._executors:
                raise ValueError(f"two executors for fault type {name!r}")
            self._executors[name] = cls
        self._guard = LabGuard() if guard is None else guard
        self._clock: Clock = SystemClock() if clock is None else clock
        self._dispatcher: Dispatcher = ThreadDispatcher() if dispatcher is None else dispatcher
        self._audit = audit
        self.metrics = FaultMetrics() if metrics is None else metrics
        self._runtime = runtime
        self._faults: dict[str, _Entry] = {}
        self.leases = LeaseManager(self._on_lease_end, clock=self._clock)

    # --- read side ------------------------------------------------------------------------

    def health(self) -> Health:
        """Return the liveness answer."""
        return Health(
            injector=self.config.injector, version=self.config.version, rank=self.config.rank
        )

    def capabilities(self) -> Capabilities:
        """Return the fault types and features of this injector."""
        return Capabilities(
            fault_types=sorted(self._executors), features=dict(self.config.features)
        )

    def list_faults(self) -> list[FaultRecord]:
        """Return every known fault, oldest request first."""
        return [entry.record for entry in self._faults.values()]

    def get_fault(self, fault_id: str) -> FaultRecord:
        """Return one fault.

        Raises:
            FaultNotFoundError: If the id is unknown.
        """
        return self._entry(fault_id).record

    # --- write side -----------------------------------------------------------------------

    async def inject(self, request: InjectRequest) -> tuple[FaultRecord, bool]:
        """Inject a fault, idempotently on ``request.id``.

        Returns:
            The record, and True if this call created the fault (False for a retry).

        Raises:
            FaultConflictError: The id exists with a different request (409).
            UnknownFaultTypeError: This injector does not execute the type (422).
            GuardRefusedError: The lab guard refused (403).
            FaultRejectedError: The params or the executor's pre-checks refused (400).
            InjectionFailedError: Applying failed; recovery has been attempted (500).
        """
        existing = self._faults.get(request.id)
        if existing is not None:
            if existing.request != request:
                raise FaultConflictError(
                    f"fault {request.id!r} already exists with a different request"
                )
            return existing.record, False
        cls = self._executors.get(request.type)
        if cls is None:
            raise UnknownFaultTypeError(
                request.type,
                f"this injector ({self.config.injector}) does not execute {request.type!r}; "
                f"it executes: {', '.join(sorted(self._executors)) or 'nothing'}",
            )
        try:
            self._guard.check(self.config.guard_target)
            params = cls.info.params_model.model_validate(request.params)
        except GuardRefusedError as exc:
            await self._rejected(request, exc.decision.reason)
            raise
        except ValidationError as exc:
            await self._rejected(request, str(exc))
            raise FaultRejectedError(f"invalid params for {request.type}: {exc}") from exc
        entry = self._new_entry(cls, params, request)
        self._faults[request.id] = entry  # reserve the id before the first await
        try:
            await self._dispatcher.run(entry.fault.validate)
        except FaultRejectedError as exc:
            del self._faults[request.id]
            await self._rejected(request, str(exc))
            raise
        except Exception as exc:
            del self._faults[request.id]  # nothing was changed yet
            self.metrics.injections.labels(request.type, "failed").inc()
            error = f"pre-checks failed: {exc!r}"
            await self._write_audit(AuditAction.INJECT, AuditResult.FAILED, request, error=error)
            raise InjectionFailedError(error) from exc
        # The lease starts before inject(), so even a fault that hangs while applying is undone.
        lease = self.leases.grant(request.id, request.ttl, max_ttl=cls.info.max_ttl)
        try:
            await self._dispatcher.run(lambda: entry.fault.inject(entry.handle))
        except Exception as exc:
            entry.settled.set()
            await self._inject_failed(entry, exc)
        entry.settled.set()
        entry.record = entry.record.model_copy(
            update={
                "state": FaultState.ACTIVE,
                "injected_at": self._clock.now(),
                "lease_expires_at": lease.expires_at,
                "details": self._details(entry),
            }
        )
        self.metrics.active.labels(request.type, request.id, self.config.injector).set(1)
        self.metrics.injections.labels(request.type, "ok").inc()
        await self._write_audit(AuditAction.INJECT, AuditResult.OK, request, entry.record.details)
        return entry.record, True

    async def renew(self, fault_id: str, ttl: timedelta | None = None) -> FaultRecord:
        """Extend an active fault's lease (the heartbeat).

        Raises:
            FaultNotFoundError: Unknown id (404).
            FaultConflictError: The fault is not active, or its lease has expired (409).
        """
        entry = self._entry(fault_id)
        if entry.record.state is not FaultState.ACTIVE:
            raise FaultConflictError(f"fault {fault_id!r} is {entry.record.state}, not active")
        try:
            lease = self.leases.renew(fault_id, ttl)
        except LeaseError as exc:
            raise FaultConflictError(str(exc)) from exc
        entry.record = entry.record.model_copy(update={"lease_expires_at": lease.expires_at})
        return entry.record

    async def recover(self, fault_id: str) -> FaultRecord:
        """Recover a fault now (``DELETE``). Idempotent: a recovered fault returns its record.

        Raises:
            FaultNotFoundError: Unknown id (404).
            RecoveryFailedError: The executor's recover raised; it is retried by the reaper.
        """
        entry = self._entry(fault_id)
        await self.leases.recover(fault_id, RecoveryReason.DELETE)
        return entry.record

    async def panic(self) -> PanicResult:
        """Recover every leased fault now. One failure never stops the others."""
        outcomes = await self.leases.recover_all(RecoveryReason.PANIC)
        result = PanicResult(
            recovered=[o.fault_id for o in outcomes if o.ok],
            failed=[o.fault_id for o in outcomes if not o.ok],
        )
        details: dict[str, JsonValue] = {"recovered": list(result.recovered)}
        if result.failed:
            details["failed"] = list(result.failed)
        result_kind = AuditResult.FAILED if result.failed else AuditResult.OK
        await self._append(
            AuditRecord(
                ts=self._clock.now(),
                actor=self.config.actor,
                component=self.config.injector,
                action=AuditAction.PANIC,
                result=result_kind,
                target=self.config.guard_target,
                reason=RecoveryReason.PANIC,
                details=details,
            )
        )
        return result

    async def run(self, stop: asyncio.Event) -> None:
        """Run the dead-man loop until ``stop`` is set (the app's background task)."""
        await self.leases.run(stop, poll_interval=self.config.lease_poll_interval)

    # --- internals ------------------------------------------------------------------------

    def _entry(self, fault_id: str) -> _Entry:
        try:
            return self._faults[fault_id]
        except KeyError:
            raise FaultNotFoundError(f"no fault {fault_id!r} on this injector") from None

    def _new_entry(self, cls: FaultClass, params: FaultParams, request: InjectRequest) -> _Entry:
        ctx = FaultContext(
            fault_id=request.id,
            seed=request.seed,
            rng=seeded_rng(request.seed, request.id),
            experiment=request.experiment,
            runtime=self._runtime,
        )
        handle = FaultHandle(
            fault_id=request.id, type_name=request.type, created_at=self._clock.now()
        )
        record = FaultRecord(id=request.id, type=request.type, state=FaultState.INJECTING)
        return _Entry(request=request, fault=cls(params, ctx), handle=handle, record=record)

    def _details(self, entry: _Entry) -> dict[str, JsonValue]:
        try:
            return dict(entry.fault.status(entry.handle).details)
        except Exception:
            logger.exception("fault status failed", extra={"fault_id": entry.request.id})
            return dict(entry.handle.details)

    async def _inject_failed(self, entry: _Entry, exc: Exception) -> NoReturn:
        request = entry.request
        logger.exception("injection failed; recovering", extra={"fault_id": request.id})
        error = f"injection failed: {exc!r}"
        entry.record = entry.record.model_copy(update={"state": FaultState.FAILED, "error": error})
        self.metrics.injections.labels(request.type, "failed").inc()
        await self._write_audit(AuditAction.INJECT, AuditResult.FAILED, request, error=error)
        try:
            await self.leases.recover(request.id, RecoveryReason.DELETE)
        except RecoveryFailedError:
            logger.exception("recovery after a failed injection failed; the reaper retries")
        raise InjectionFailedError(f"{error}; recovery has been attempted") from exc

    async def _on_lease_end(self, lease: Lease, reason: RecoveryReason) -> None:
        """The LeaseManager callback: undo the fault. Raises to have the reaper retry it."""
        entry = self._faults[lease.fault_id]
        await entry.settled.wait()
        failed_inject = entry.record.state is FaultState.FAILED and entry.record.injected_at is None
        if not failed_inject:
            entry.record = entry.record.model_copy(update={"state": FaultState.RECOVERING})
        try:
            await self._dispatcher.run(lambda: entry.fault.recover(entry.handle))
        except Exception as exc:
            error = f"recovery failed: {exc!r}"
            entry.record = entry.record.model_copy(
                update={"state": FaultState.FAILED, "error": error}
            )
            await self._write_audit(
                AuditAction.RECOVER, AuditResult.FAILED, entry.request, reason=reason, error=error
            )
            raise
        update: dict[str, object] = {
            "recovered_at": self._clock.now(),
            "recovery_reason": str(reason),
            "lease_expires_at": None,
            "details": self._details(entry),
        }
        if not failed_inject:
            update.update(state=FaultState.RECOVERED, error=None)
        entry.record = entry.record.model_copy(update=update)
        if not failed_inject:
            self.metrics.active.labels(
                entry.request.type, lease.fault_id, self.config.injector
            ).set(0)
        self.metrics.recoveries.labels(entry.request.type, str(reason)).inc()
        await self._write_audit(
            AuditAction.RECOVER, AuditResult.OK, entry.request, entry.record.details, reason=reason
        )

    async def _rejected(self, request: InjectRequest, reason: str) -> None:
        self.metrics.injections.labels(request.type, "rejected").inc()
        await self._write_audit(AuditAction.INJECT, AuditResult.REJECTED, request, reason=reason)

    async def _write_audit(
        self,
        action: AuditAction,
        result: AuditResult,
        request: InjectRequest,
        details: Mapping[str, JsonValue] | None = None,
        *,
        reason: str | None = None,
        error: str | None = None,
    ) -> None:
        await self._append(
            AuditRecord(
                ts=self._clock.now(),
                actor=self.config.actor,
                component=self.config.injector,
                action=action,
                result=result,
                fault_id=request.id,
                fault_type=request.type,
                target=self.config.guard_target,
                experiment=request.experiment,
                params=dict(request.params),
                seed=request.seed,
                reason=None if reason is None else str(reason),
                details=dict(details or {}),
                error=error,
            )
        )

    async def _append(self, record: AuditRecord) -> None:
        if self._audit is None:
            return
        try:
            await asyncio.to_thread(self._audit.append, record)
        except Exception:
            # A full disk must not turn a successful recovery into a failure; log it loudly.
            logger.exception("cannot write the audit record", extra={"action": str(record.action)})
