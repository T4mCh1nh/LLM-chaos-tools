"""Panic: recover every fault on every known injector, now (FR-23, UC-03).

Panic has two halves:

- **Injector side.** An FCP server answers ``POST /v1/panic`` with
  :meth:`~llm_chaos.safety.leases.LeaseManager.recover_all` (wired by LC-012).
- **Caller side (this module).** Find the injectors and call panic on all of them at once.
  The HTTP call is injected as a :class:`PanicSender`, because ``safety`` may not import
  httpx (docs/03 "Layering rules"). ``control.FcpClient`` (LC-012) provides it and
  ``llmchaos panic`` (LC-015) wires it.

Panic is never gated by the lab guard: undoing faults must work even after lab mode was
switched off. One unreachable injector never stops the others.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Final, Protocol

from pydantic import BaseModel, ConfigDict

from llm_chaos.safety.audit import AuditAction, AuditLog, AuditRecord, AuditResult, default_actor
from llm_chaos.safety.clock import Clock, SystemClock
from llm_chaos.safety.errors import AuditLogError, PanicConfigError

__all__ = [
    "ENGINE_PORT_BASE_ENV",
    "NODE_AGENT_PORT_ENV",
    "PROXY_PORT_ENV",
    "TP_SIZE_ENV",
    "InjectorEndpoint",
    "InjectorKind",
    "PanicOutcome",
    "PanicReport",
    "PanicSender",
    "endpoints_from_env",
    "run_panic",
]

logger = logging.getLogger(__name__)

PROXY_PORT_ENV: Final = "LLMCHAOS_PROXY_FCP_PORT"
NODE_AGENT_PORT_ENV: Final = "LLMCHAOS_NODE_AGENT_PORT"
ENGINE_PORT_BASE_ENV: Final = "LLMCHAOS_ENGINE_FCP_PORT_BASE"
TP_SIZE_ENV: Final = "VLLM_TP_SIZE"
_MAX_PORT: Final = 65535


class InjectorKind(StrEnum):
    """The injectors that serve FCP (the spec's ``injector`` values, without ``k8s``)."""

    PROXY = "proxy"
    NODE = "node"
    ENGINE = "engine"


class InjectorEndpoint(BaseModel):
    """Where one injector serves FCP.

    Attributes:
        name: A unique label: ``proxy``, ``node`` or ``engine-<rank>``.
        kind: The injector kind.
        url: The base URL of its FCP server, such as ``http://127.0.0.1:9401``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    kind: InjectorKind
    url: str


class PanicOutcome(BaseModel):
    """The result of panic on one injector."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    endpoint: InjectorEndpoint
    ok: bool
    recovered: list[str] = []
    error: str | None = None


class PanicReport(BaseModel):
    """The result of panic on every injector, in the order they were given."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    outcomes: list[PanicOutcome]

    @property
    def ok(self) -> bool:
        """True if every injector confirmed the panic."""
        return all(outcome.ok for outcome in self.outcomes)

    @property
    def recovered(self) -> list[str]:
        """Every fault id the injectors reported as recovered."""
        return [fault_id for outcome in self.outcomes for fault_id in outcome.recovered]


class PanicSender(Protocol):
    """Sends ``POST /v1/panic`` to one injector and returns the recovered fault ids.

    It raises on any failure (connection refused, timeout, non-2xx). It owns the timeout.
    """

    async def __call__(self, endpoint: InjectorEndpoint) -> list[str]:
        """Call panic on ``endpoint``."""
        ...


def _port(env: Mapping[str, str], name: str) -> int | None:
    raw = env.get(name, "").strip()
    if not raw:
        return None
    try:
        port = int(raw)
    except ValueError:
        port = 0
    if not 1 <= port <= _MAX_PORT:
        raise PanicConfigError(f"{name}={raw!r} is not a port: use an integer from 1 to 65535")
    return port


def _tp_size(env: Mapping[str, str]) -> int:
    raw = env.get(TP_SIZE_ENV, "").strip() or "1"
    try:
        size = int(raw)
    except ValueError:
        size = 0
    if size < 1:
        raise PanicConfigError(
            f"{TP_SIZE_ENV}={raw!r} is not a tensor-parallel size: use 1 or more"
        )
    return size


def _url(host: str, port: int) -> str:
    return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"


def endpoints_from_env(
    environ: Mapping[str, str] | None = None, *, host: str = "127.0.0.1"
) -> list[InjectorEndpoint]:
    """Build the injector endpoints from the ports in ``.env``.

    The proxy uses ``LLMCHAOS_PROXY_FCP_PORT``, the node agent ``LLMCHAOS_NODE_AGENT_PORT``,
    and engine rank ``r`` uses ``LLMCHAOS_ENGINE_FCP_PORT_BASE + r`` for ``VLLM_TP_SIZE``
    ranks (default 1). An injector whose port is unset is skipped.

    Args:
        environ: The environment to read. Defaults to ``os.environ``.
        host: The host the FCP servers bind to (127.0.0.1 by default, NFR-09).

    Returns:
        The endpoints, proxy first, then the node agent, then the engine ranks.

    Raises:
        PanicConfigError: If a port or the TP size is not a valid number.
    """
    # TODO(LC-014): also read runs/<latest>/targets.json once LC-014 defines that file.
    env = os.environ if environ is None else environ
    endpoints: list[InjectorEndpoint] = []
    proxy = _port(env, PROXY_PORT_ENV)
    if proxy is not None:
        endpoints.append(
            InjectorEndpoint(name="proxy", kind=InjectorKind.PROXY, url=_url(host, proxy))
        )
    node = _port(env, NODE_AGENT_PORT_ENV)
    if node is not None:
        endpoints.append(
            InjectorEndpoint(name="node", kind=InjectorKind.NODE, url=_url(host, node))
        )
    base = _port(env, ENGINE_PORT_BASE_ENV)
    if base is not None:
        size = _tp_size(env)
        if base + size - 1 > _MAX_PORT:
            raise PanicConfigError(
                f"{ENGINE_PORT_BASE_ENV}={base} + {TP_SIZE_ENV}={size} passes port {_MAX_PORT}"
            )
        endpoints.extend(
            InjectorEndpoint(
                name=f"engine-{rank}", kind=InjectorKind.ENGINE, url=_url(host, base + rank)
            )
            for rank in range(size)
        )
    return endpoints


async def run_panic(
    endpoints: Sequence[InjectorEndpoint],
    send: PanicSender,
    *,
    audit: AuditLog | None = None,
    actor: str | None = None,
    component: str = "cli",
    clock: Clock | None = None,
) -> PanicReport:
    """Call panic on every injector at once and collect the results.

    Args:
        endpoints: The injectors, for example from :func:`endpoints_from_env`.
        send: The HTTP call (see :class:`PanicSender`).
        audit: If given, one ``panic`` record per injector is appended. A failure to write
            the audit is logged and does not hide the panic result.
        actor: Who triggered panic. Defaults to :func:`default_actor`.
        component: Which process triggered panic.
        clock: The time source for audit records.

    Returns:
        One outcome per endpoint. Failures are reported, never raised.

    Raises:
        PanicConfigError: If ``endpoints`` is empty: a panic that reaches nothing must not
            look like a success.
    """
    if not endpoints:
        raise PanicConfigError(
            f"no injector to call: set {PROXY_PORT_ENV}, {NODE_AGENT_PORT_ENV} or "
            f"{ENGINE_PORT_BASE_ENV}, or pass the endpoints"
        )
    results = await asyncio.gather(
        *(send(endpoint) for endpoint in endpoints), return_exceptions=True
    )
    outcomes = []
    for endpoint, result in zip(endpoints, results, strict=True):
        if isinstance(result, BaseException):
            error = f"{type(result).__name__}: {result}"
            logger.error(
                "panic failed on an injector",
                extra={"injector": endpoint.name, "url": endpoint.url, "error": error},
            )
            outcomes.append(PanicOutcome(endpoint=endpoint, ok=False, error=error))
        else:
            outcomes.append(PanicOutcome(endpoint=endpoint, ok=True, recovered=list(result)))
    report = PanicReport(outcomes=outcomes)
    if audit is not None:
        # File I/O with fsync: keep it off the event loop (AGENTS.md §7).
        await asyncio.to_thread(
            _audit, audit, report, actor or default_actor(), component, clock or SystemClock()
        )
    return report


def _audit(audit: AuditLog, report: PanicReport, actor: str, component: str, clock: Clock) -> None:
    for outcome in report.outcomes:
        record = AuditRecord(
            ts=clock.now(),
            actor=actor,
            component=component,
            action=AuditAction.PANIC,
            result=AuditResult.OK if outcome.ok else AuditResult.FAILED,
            target=outcome.endpoint.url,
            reason="panic",
            details={"injector": outcome.endpoint.name, "recovered": list(outcome.recovered)},
            error=outcome.error,
        )
        try:
            audit.append(record)
        except AuditLogError:
            logger.exception("panic done, but its audit record was not written")
