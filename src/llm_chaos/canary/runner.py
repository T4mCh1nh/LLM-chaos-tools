"""Run the probe sets of a ``spec.canary`` against one target, continuously.

The same runner backs both modes: the orchestrator embeds it during an experiment
(``mode: embedded``), and the canary service wraps it in an HTTP app (``service.py``).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import TracebackType
from urllib.parse import urlsplit

import httpx
import numpy as np

from llm_chaos.canary.detectors import ThresholdState
from llm_chaos.canary.errors import CanaryConfigError
from llm_chaos.canary.golden import (
    EchoChecksumRecord,
    GoldenExactRecord,
    ProbeRecord,
    ProbeSet,
    check_target,
    load_probe_set,
)
from llm_chaos.canary.probes import ProbeContext, run_echo_checksum, run_golden_exact
from llm_chaos.canary.results import AlertState, CanaryStatus, Outcome, ProbeResult, ProbeSetStatus
from llm_chaos.canary.scheduler import RecordCycle, TokenBudget, jittered
from llm_chaos.canary.signals import SIGNAL_SOURCES, PassRatioWindow
from llm_chaos.observability.metrics import CanaryMetrics
from llm_chaos.spec import CanarySpec, ProbeKind, Signal
from llm_chaos.spec.canary import ThresholdDetector

__all__ = ["CanaryRunner", "Sleep"]

logger = logging.getLogger(__name__)

Sleep = Callable[[float], Awaitable[None]]


@dataclass
class _SetState:
    probe_set: ProbeSet
    interval: float
    cycle: RecordCycle[ProbeRecord]
    rng: np.random.Generator  # jitter
    nonce_rng: np.random.Generator
    window: PassRatioWindow
    status: ProbeSetStatus


class CanaryRunner:
    """Probes one target on a schedule and keeps the signals, alerts and metrics current.

    Use it as an async context manager, or call :meth:`run_once` to drive it by hand.

    Args:
        canary: ``spec.canary``. Its probe set refs are read at once, so a bad set fails here.
        base_url: The target's OpenAI base URL. The caller picks the proxy or the engine
            according to ``canary.via``.
        model: The served model name; also checked against each set's meta file (FR-39).
        seed: Seeds every random draw (jitter, record order, nonces).
        base_dir: Relative probe set refs are read from here.
        target: The target label; defaults to the host and port of ``base_url``.
        metrics: Where to export; a new registry by default.
        on_result: Called with every result, for example to write ``canary.jsonl``.
        client: The HTTP client to use; the runner makes and closes its own by default.
        window: Length of the ``pass_ratio`` window.
        timeout: Seconds before a probe request is an error.
        clock: Monotonic seconds; injectable for tests.
        sleep: Awaited between ticks; injectable for tests.

    Raises:
        CanaryConfigError: ``mode: external``, an unsupported detector kind, a detector whose
            signal no probe set produces, or the same probe set listed twice.
        ProbeSetError: A probe set cannot be loaded or was built for another model.
    """

    def __init__(
        self,
        canary: CanarySpec,
        *,
        base_url: str,
        model: str,
        seed: int,
        base_dir: Path = Path(),
        target: str | None = None,
        metrics: CanaryMetrics | None = None,
        on_result: Callable[[ProbeResult], None] | None = None,
        client: httpx.AsyncClient | None = None,
        window: timedelta = timedelta(seconds=60),
        timeout: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if canary.mode != "embedded":
            raise CanaryConfigError("mode external reads a canary service; it runs no probes")
        self.canary = canary
        self.base_url = base_url
        self.model = model
        self.target = target or urlsplit(base_url).netloc
        self.metrics = CanaryMetrics() if metrics is None else metrics
        self._on_result = on_result
        self._client = client
        self._own_client = client is None
        self._timeout = timeout
        self._clock = clock
        self._sleep = sleep
        self._budget = TokenBudget(canary.budget.max_tokens_per_minute, clock)
        self._window = PassRatioWindow(window.total_seconds())
        self._sets = self._load_sets(base_dir, seed, window.total_seconds())
        self._detectors = self._check_detectors()
        self._alert_since: dict[str, datetime | None] = {d.spec.name: None for d in self._detectors}
        self._tasks: list[asyncio.Task[None]] = []
        for detector in self._detectors:
            self.metrics.alert.labels(detector.spec.name, self.target).set(0)

    # --- lifecycle ---------------------------------------------------------------------

    async def __aenter__(self) -> CanaryRunner:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.stop()

    async def start(self) -> None:
        """Start one background task per probe set."""
        if self._tasks:
            return
        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self.base_url)
        self._tasks = [
            asyncio.create_task(self._loop(state), name=f"canary:{state.status.probe_set}")
            for state in self._sets
        ]

    async def stop(self) -> None:
        """Stop the probe tasks and close the client the runner made."""
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if self._own_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    # --- probing -----------------------------------------------------------------------

    async def run_once(self, index: int = 0) -> ProbeResult | None:
        """Run the next record of probe set ``index`` now.

        Returns:
            The result, or None when the token budget skipped the probe.
        """
        state = self._sets[index]
        record = state.cycle.next()
        cost = _estimated_cost(record)
        if not self._budget.allows(cost):
            state.status = state.status.model_copy(update={"skipped": state.status.skipped + 1})
            logger.info(
                "canary probe skipped: token budget",
                extra={"probe_set": state.status.probe_set, "probe_id": record.id},
            )
            return None
        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self.base_url)
        ctx = ProbeContext(
            self._client, self.model, self.target, state.status.probe_set, self._timeout
        )
        if isinstance(record, GoldenExactRecord):
            result = await run_golden_exact(record, ctx)
        else:
            result = await run_echo_checksum(record, ctx, state.nonce_rng)
        self._budget.spend(result.tokens if result.tokens is not None else cost)
        self._record(state, result)
        return result

    async def _loop(self, state: _SetState) -> None:
        index = self._sets.index(state)
        # A random first offset keeps several probe sets from starting in step.
        await self._sleep(float(state.rng.uniform(0.0, state.interval)))
        while True:
            try:
                await self.run_once(index)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "canary probe set stopped", extra={"probe_set": state.status.probe_set}
                )
                raise
            await self._sleep(jittered(state.interval, state.rng))

    def _record(self, state: _SetState, result: ProbeResult) -> None:
        now = self._clock()
        state.window.add(now, result.outcome)
        self._window.add(now, result.outcome)
        counts = {
            Outcome.PASS: "passed",
            Outcome.FAIL: "failed",
            Outcome.ERROR: "errors",
        }
        field = counts[result.outcome]
        ratio = state.window.value(now)
        state.status = state.status.model_copy(
            update={field: getattr(state.status, field) + 1, "pass_ratio": ratio}
        )
        m = self.metrics
        m.probes.labels(result.probe_set, result.kind.value, self.target, result.outcome).inc()
        m.latency.labels(result.kind.value).observe(result.latency_s)
        m.pass_ratio.labels(result.probe_set, self.target).set(_gauge(ratio))
        if result.outcome is Outcome.FAIL:
            logger.info(
                "canary probe failed",
                extra={"probe_set": result.probe_set, "probe_id": result.probe_id},
            )
        self._evaluate(now)
        if self._on_result is not None:
            self._on_result(result)

    def _evaluate(self, now: float) -> None:
        for detector in self._detectors:
            was = detector.firing
            firing = detector.update(self.signal(detector.spec.signal, now), now)
            if firing == was:
                continue
            name = detector.spec.name
            self.metrics.alert.labels(name, self.target).set(1 if firing else 0)
            self._alert_since[name] = datetime.now(UTC) if firing else None
            log = logger.warning if firing else logger.info
            log(
                "canary alert fired" if firing else "canary alert cleared",
                extra={"detector": name, "target": self.target},
            )

    # --- reading -----------------------------------------------------------------------

    def signal(self, signal: Signal, now: float | None = None) -> float | None:
        """The current value of ``signal`` for this target; None without data.

        Only ``pass_ratio`` has producers in this version.
        """
        if signal is Signal.PASS_RATIO:
            return self._window.value(self._clock() if now is None else now)
        return None

    @property
    def running(self) -> bool:
        """Whether the probe tasks run."""
        return bool(self._tasks)

    @property
    def alerts(self) -> dict[str, bool]:
        """Whether each detector fires, by name."""
        return {d.spec.name: d.firing for d in self._detectors}

    def status(self) -> CanaryStatus:
        """A snapshot for ``/v1/canary/status``."""
        kinds = {state.probe_set.kind for state in self._sets}
        produced = [s for s in Signal if SIGNAL_SOURCES[s] & kinds]
        return CanaryStatus(
            target=self.target,
            signals={s.value: self.signal(s) for s in produced},
            alerts=[
                AlertState(
                    detector=d.spec.name,
                    signal=d.spec.signal.value,
                    firing=d.firing,
                    since=self._alert_since[d.spec.name],
                )
                for d in self._detectors
            ],
            probe_sets=[state.status for state in self._sets],
        )

    # --- configuration -----------------------------------------------------------------

    def _load_sets(self, base_dir: Path, seed: int, window: float) -> list[_SetState]:
        refs = self.canary.probe_sets
        seen: set[tuple[str, ProbeKind]] = set()
        children = np.random.SeedSequence(seed).spawn(len(refs))
        states: list[_SetState] = []
        for ref, child in zip(refs, children, strict=True):
            if (ref.ref, ref.kind) in seen:
                raise CanaryConfigError(f"probe set {ref.ref} ({ref.kind.value}) is listed twice")
            seen.add((ref.ref, ref.kind))
            path = Path(ref.ref)
            probe_set = load_probe_set(path if path.is_absolute() else base_dir / path, ref.kind)
            check_target(probe_set, self.model)
            order, jitter, nonces = (np.random.default_rng(s) for s in child.spawn(3))
            states.append(
                _SetState(
                    probe_set=probe_set,
                    interval=ref.interval.total_seconds(),
                    cycle=RecordCycle(probe_set.records, order),
                    rng=jitter,
                    nonce_rng=nonces,
                    window=PassRatioWindow(window),
                    status=ProbeSetStatus(probe_set=probe_set.label, kind=ref.kind),
                )
            )
        return states

    def _check_detectors(self) -> list[ThresholdState]:
        kinds = {state.probe_set.kind for state in self._sets}
        detectors: list[ThresholdState] = []
        for spec in self.canary.detectors:
            if not isinstance(spec, ThresholdDetector):
                raise CanaryConfigError(
                    f"detector {spec.name}: kind {spec.kind} is not supported yet (LC-035)"
                )
            if not SIGNAL_SOURCES[spec.signal] & kinds:
                raise CanaryConfigError(
                    f"detector {spec.name}: no probe set produces signal {spec.signal.value}"
                )
            detectors.append(ThresholdState(spec))
        return detectors


def _estimated_cost(record: ProbeRecord) -> int:
    """Prompt tokens (about 4 characters each) plus the generation cap."""
    if isinstance(record, EchoChecksumRecord):
        chars = len(record.template) + record.nonce_length
    elif record.prompt is not None:
        chars = len(record.prompt)
    else:
        chars = sum(len(m.content) for m in record.messages or [])
    return chars // 4 + 1 + record.max_tokens


def _gauge(value: float | None) -> float:
    return math.nan if value is None else value
