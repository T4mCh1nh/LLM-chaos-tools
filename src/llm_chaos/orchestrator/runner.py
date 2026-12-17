"""Run one experiment end to end (orchestrator README, "Phases").

PRECHECK → STEADY_STATE → INJECT → OBSERVE → RECOVER → VERIFY → REPORT → DONE. RECOVER runs
whatever happens after PRECHECK: a failed steady state, an abort condition, a failed inject,
an error, or a cancellation (Ctrl-C).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from llm_chaos.control import FcpClient
from llm_chaos.errors import FcpError, LLMChaosError
from llm_chaos.observability.events import (
    ConditionResult,
    FaultInjected,
    LoadSkipped,
    PhaseChanged,
    RunAborted,
)
from llm_chaos.observability.prometheus import PrometheusClient
from llm_chaos.orchestrator.baselines import AlertBook, ClassicMonitor
from llm_chaos.orchestrator.conditions import (
    CanarySource,
    ConditionReader,
    ConditionTracker,
    EmbeddedCanary,
    ExternalCanary,
)
from llm_chaos.orchestrator.config import OrchestratorConfig
from llm_chaos.orchestrator.connectors import Connectors, LoadDriver
from llm_chaos.orchestrator.errors import PrecheckError
from llm_chaos.orchestrator.faults import FaultDriver, FaultRun
from llm_chaos.orchestrator.rundir import RunDirectory, run_id_for
from llm_chaos.orchestrator.summary import (
    ConditionSummary,
    FaultSummary,
    PhaseTime,
    RunSummary,
    VerifySummary,
)
from llm_chaos.orchestrator.targets import (
    TargetsFile,
    check_supported,
    guard_targets,
    injector_endpoints,
)
from llm_chaos.orchestrator.timeline import observe_end, plan_faults
from llm_chaos.orchestrator.verdict import decide
from llm_chaos.safety import AuditLog, LabGuard, default_actor
from llm_chaos.spec import Condition, Experiment

__all__ = ["Orchestrator", "RunResult"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunResult:
    """Where the run directory is, and what happened."""

    path: Path
    summary: RunSummary


class Orchestrator:
    """Runs experiments.

    Args:
        config: Runs directory, FCP token, dry run, audit log.
        guard: The lab guard; reads the environment by default.
        connectors: HTTP factories; the real ones by default.
        load_driver: Generates load; None until LC-017 (the load is then skipped, with an
            event).
        clock: Monotonic seconds.
    """

    def __init__(
        self,
        config: OrchestratorConfig,
        *,
        guard: LabGuard | None = None,
        connectors: Connectors | None = None,
        load_driver: LoadDriver | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.guard = LabGuard() if guard is None else guard
        self.connectors = Connectors() if connectors is None else connectors
        self.load_driver = load_driver
        self.clock = clock

    async def run(self, exp: Experiment) -> RunResult:
        """Run ``exp`` (resolved: its seed set) and return the run directory and summary.

        Raises:
            UnsupportedSpecError, GuardRefusedError, PrecheckError: PRECHECK refused; nothing
                was injected. The run directory and its summary exist all the same.
        """
        run = _Run(self, exp)
        try:
            await run.execute()
        finally:
            await run.finish()
        return RunResult(run.dir.path, run.summary)


@dataclass
class _Run:
    orch: Orchestrator
    exp: Experiment
    dir: RunDirectory = field(init=False)
    summary: RunSummary = field(init=False)
    faults: list[FaultRun] = field(default_factory=list)
    clients: dict[str, FcpClient] = field(default_factory=dict)
    canary: CanarySource | None = None
    reader: ConditionReader = field(init=False)
    prometheus: PrometheusClient | None = None
    classic: ClassicMonitor | None = None
    canary_book: AlertBook = field(init=False)
    driver: FaultDriver = field(init=False)

    def __post_init__(self) -> None:
        started = datetime.now(UTC)
        seed = self.exp.spec.seed
        if seed is None:
            raise ValueError("the experiment has no seed: load it with load_experiment")
        self.run_id = run_id_for(started)
        cfg = self.orch.config
        self.dir = RunDirectory(cfg.runs_dir, self.exp.metadata.name, self.run_id)
        self.summary = RunSummary(
            experiment=self.exp.metadata.name,
            run_id=self.run_id,
            seed=seed,
            dry_run=cfg.dry_run,
            started_at=started,
        )
        self.reader = ConditionReader(None, None)
        self.canary_book = AlertBook("canary", self.summary.canary_alerts, self.dir.emit, self.ttd)
        audit = AuditLog(cfg.audit_path) if cfg.audit_path is not None else None
        self.driver = FaultDriver(
            self.exp.metadata.name, self.clients, self.dir.emit, audit, default_actor()
        )
        self.dir.write_spec(self.exp)

    # --- phases ------------------------------------------------------------------------

    async def execute(self) -> None:
        try:
            await self.precheck()
        except LLMChaosError as exc:
            self.summary.outcome = "precheck_failed"
            self.summary.abort_reason = str(exc)
            raise
        if self.orch.config.dry_run:
            self.plan_only()
            return
        async with AsyncExitStack() as stack:
            try:
                await self.start_monitoring(stack)
                if await self.steady_state():
                    await self.inject_observe()
            except asyncio.CancelledError:
                self.abort("RUN", "interrupted")
                raise
            except LLMChaosError as exc:
                self.abort("RUN", f"{type(exc).__name__}: {exc}")
            finally:
                await self.recover()
            if self.summary.outcome == "completed":
                await self.verify()
            self.phase("REPORT")
        self.phase("DONE")

    async def precheck(self) -> None:
        self.phase("PRECHECK")
        check_supported(self.exp)
        guard_targets(self.exp, self.orch.guard)
        planned = plan_faults(self.exp, self.run_id)
        endpoints = injector_endpoints(self.exp)
        self.dir.write_targets(
            TargetsFile(experiment=self.exp.metadata.name, run_id=self.run_id, injectors=endpoints)
        )
        token = self.orch.config.fcp_token
        for endpoint in endpoints:
            self.clients[endpoint.url] = self.orch.connectors.fcp(endpoint.url, token)
        capabilities: dict[str, set[str]] = {}
        for endpoint in endpoints:
            client = self.clients[endpoint.url]
            try:
                await client.healthz()
                capabilities[endpoint.url] = set((await client.capabilities()).fault_types)
            except FcpError as exc:
                raise PrecheckError(f"injector {endpoint.name} ({endpoint.url}): {exc}") from exc
        for p in planned:
            if p.step.type not in capabilities[p.url]:
                raise PrecheckError(
                    f"faults.{p.step.name}: injector {p.step.injector} at {p.url} cannot "
                    f"execute {p.step.type}"
                )
            summary = FaultSummary(
                name=p.step.name,
                type=p.step.type,
                injector=p.step.injector.value,
                fault_id=p.fault_id,
            )
            self.summary.faults.append(summary)
            self.faults.append(FaultRun(p, summary))

    def plan_only(self) -> None:
        self.summary.outcome = "dry_run"
        for run in self.faults:
            p = run.planned
            self.dir.emit(
                FaultInjected(
                    name=p.step.name,
                    fault_id=p.fault_id,
                    fault_type=p.step.type,
                    injector=p.step.injector.value,
                    planned=True,
                    details={"startS": p.start_s, "endS": p.end_s},
                )
            )
        self.phase("DONE")

    async def start_monitoring(self, stack: AsyncExitStack) -> None:
        spec, conn = self.exp.spec, self.orch.connectors
        if spec.targets.prometheus is not None:
            self.prometheus = conn.prometheus(spec.targets.prometheus.url)
            stack.push_async_callback(self.prometheus.aclose)
        canary = spec.canary
        if canary is not None and canary.mode == "external" and canary.url is not None:
            self.canary = ExternalCanary(canary.url, conn.canary_status)
        elif canary is not None:
            runner = conn.canary(
                canary,
                base_url=self.data_url(canary.via),
                model=spec.targets.engine.model,
                seed=self.summary.seed,
                base_dir=self.orch.config.base_dir,
                on_result=self.dir.write_probe,
            )
            await stack.enter_async_context(runner)
            self.canary = EmbeddedCanary(runner)
        self.reader = ConditionReader(self.canary, self.prometheus)
        proxy = spec.targets.proxy
        self.classic = ClassicMonitor(
            spec.targets.engine.base_url.rstrip("/") + "/health",
            conn.health,
            self.prometheus,
            proxy.base_url if proxy is not None else None,
            AlertBook("classic", self.summary.classic_alerts, self.dir.emit, self.ttd),
        )
        if spec.load is not None:
            if self.orch.load_driver is None:
                reason = "load generation comes with LC-017"
                logger.warning("load skipped", extra={"reason": reason})
                self.dir.emit(LoadSkipped(reason=reason))
            else:
                await stack.enter_async_context(
                    self.orch.load_driver(
                        spec.load,
                        base_url=self.data_url("proxy"),
                        seed=self.summary.seed,
                        run_dir=self.dir.path,
                    )
                )

    async def steady_state(self) -> bool:
        self.phase("STEADY_STATE")
        ss = self.exp.spec.steady_state
        trackers = [ConditionTracker(h) for h in ss.hypotheses]
        deadline = self.clock() + ss.duration.total_seconds()
        while True:
            await asyncio.sleep(min(ss.eval_interval.total_seconds(), self.left(deadline)))
            await self.evaluate(trackers)
            if self.clock() >= deadline:
                break
        if self.classic is not None:
            p99 = await self.classic.capture_steady_p99(ss.duration.total_seconds())
            self.summary.steady_state_p99_s = p99
        failed = []
        for tr in trackers:
            holds = tr.window_holds(self.clock())
            self.condition_result("STEADY_STATE", tr, holds)
            if not holds:
                failed.append(tr.condition.name)
        if failed:
            self.abort("STEADY_STATE", f"steady state not met: {', '.join(failed)}")
            return False
        return True

    async def inject_observe(self) -> None:
        self.phase("INJECT")
        ss = self.exp.spec.steady_state
        start = self.clock()
        tasks = {
            asyncio.create_task(self.fault_timeline(run, start), name=run.planned.fault_id)
            for run in self.faults
        }
        end = start + observe_end([r.planned for r in self.faults])
        aborts = [ConditionTracker(c) for c in self.exp.spec.abort]
        self.phase("OBSERVE")
        try:
            pending = set(tasks)
            while pending or self.clock() < end:
                interval = ss.eval_interval.total_seconds()
                if pending:
                    done, pending = await asyncio.wait(
                        pending, timeout=interval, return_when=asyncio.FIRST_EXCEPTION
                    )
                    for task in done:
                        if (exc := task.exception()) is not None:
                            self.abort("INJECT", f"inject failed: {exc}")
                            return
                else:
                    await asyncio.sleep(min(interval, self.left(end)))
                await self.evaluate(aborts)
                now = self.clock()
                for tr in aborts:
                    if tr.holds_now(now):
                        self.condition_result("OBSERVE", tr, True)
                        self.abort("OBSERVE", f"abort condition {tr.condition.name} holds")
                        return
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, LLMChaosError):
                    await task

    async def fault_timeline(self, run: FaultRun, start: float) -> None:
        p = run.planned
        await asyncio.sleep(self.left(start + p.start_s))
        await self.driver.inject(run)
        if p.end_s is not None:
            await asyncio.sleep(self.left(start + p.end_s))
            await self.driver.recover(run)

    async def recover(self) -> None:
        self.phase("RECOVER")
        recovery = asyncio.ensure_future(
            asyncio.gather(*(self.driver.recover(run) for run in self.faults))
        )
        try:
            await asyncio.shield(recovery)
        except asyncio.CancelledError:
            await recovery  # finish recovering, then let the cancellation through
            raise

    async def verify(self) -> None:
        self.phase("VERIFY")
        hypotheses = self.exp.spec.steady_state
        trackers = [ConditionTracker(h) for h in hypotheses.hypotheses]
        start = self.clock()
        deadline = start + self.exp.spec.recovery.verify.total_seconds()
        while True:
            await asyncio.sleep(min(hypotheses.eval_interval.total_seconds(), self.left(deadline)))
            await self.evaluate(trackers)
            now = self.clock()
            if all(tr.holds_now(now) for tr in trackers):
                self.summary.verify = VerifySummary(passed=True, after_s=round(now - start, 3))
                break
            if now >= deadline:
                self.summary.verify = VerifySummary(passed=False)
                break
        for tr in trackers:
            self.condition_result("VERIFY", tr, tr.holds_now(self.clock()))

    # --- helpers -----------------------------------------------------------------------

    def data_url(self, via: str) -> str:
        targets = self.exp.spec.targets
        if via == "proxy" and targets.proxy is not None:
            return targets.proxy.base_url
        return targets.engine.base_url

    def clock(self) -> float:
        return self.orch.clock()

    def left(self, deadline: float) -> float:
        return max(0.0, deadline - self.clock())

    async def evaluate(self, trackers: list[ConditionTracker]) -> None:
        for tr in trackers:
            tr.observe(await self.reader.read(tr.condition), self.clock())
        await self.poll_alerts()

    async def poll_alerts(self) -> None:
        if self.canary is not None:
            target = self.canary.target
            for name, firing in (await self.canary.alerts()).items():
                self.canary_book.update(name, target, firing)
        if self.classic is not None:
            await self.classic.poll()

    def ttd(self, now: datetime) -> float | None:
        injected = [f.injected_at for f in self.summary.faults if f.injected_at is not None]
        return round((now - min(injected)).total_seconds(), 3) if injected else None

    def condition_result(self, phase: str, tr: ConditionTracker, holds: bool) -> None:
        c: Condition = tr.condition
        self.summary.conditions.append(
            ConditionSummary(phase=phase, name=c.name, holds=holds, value=tr.last)
        )
        self.dir.emit(ConditionResult(phase=phase, name=c.name, holds=holds, value=tr.last))

    def phase(self, name: str) -> None:
        self.summary.phases.append(PhaseTime(phase=name, started_at=datetime.now(UTC)))
        self.dir.emit(PhaseChanged(phase=name, dry_run=self.orch.config.dry_run))

    def abort(self, phase: str, reason: str) -> None:
        if self.summary.outcome == "aborted":
            return
        logger.warning("run aborted", extra={"phase": phase, "reason": reason})
        self.summary.outcome = "aborted"
        self.summary.abort_reason = reason
        self.dir.emit(RunAborted(phase=phase, reason=reason))

    async def finish(self) -> None:
        self.summary.finished_at = datetime.now(UTC)
        self.summary.verdict, self.summary.verdict_note = decide(self.summary)
        self.dir.write_summary(self.summary)
        self.dir.close()
        for client in self.clients.values():
            await client.aclose()
