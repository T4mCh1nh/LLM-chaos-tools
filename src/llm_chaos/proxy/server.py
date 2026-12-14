"""Wire the proxy: data app, rule table, metrics and the admin FCP app, and serve both."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI

from llm_chaos.control import FcpServerConfig, InlineDispatcher, create_fcp_app
from llm_chaos.faults.base import Fault, FaultParams, Injector
from llm_chaos.faults.registry import FaultRegistry, default_registry
from llm_chaos.observability.metrics import FaultMetrics, ProxyMetrics
from llm_chaos.proxy.app import ProxyApp, Sleep
from llm_chaos.proxy.table import RuleTable
from llm_chaos.safety import AuditLog, LabGuard, default_audit_path

__all__ = ["Proxy", "ProxyConfig", "build_proxy", "proxy_executors", "serve"]

UPSTREAM_ENV = "LLMCHAOS_PROXY_UPSTREAM"
DEFAULT_UPSTREAM = "http://localhost:8000"


def _version() -> str:
    try:
        return version("llm-chaos")
    except PackageNotFoundError:  # running from a source tree that is not installed
        return "0+unknown"


@dataclass(frozen=True)
class ProxyConfig:
    """Settings of one proxy process.

    Attributes:
        upstream: Base URL of the engine's OpenAI server. The lab guard checks its host on
            every inject.
        token: The FCP bearer token.
        host: Bind address of both servers. ``127.0.0.1`` unless set otherwise (NFR-09).
        port: Data path port (clients and the canary call it).
        admin_port: FCP and ``/metrics`` port.
        audit_path: The audit log.
    """

    upstream: str
    token: str
    host: str = "127.0.0.1"
    port: int = 8080
    admin_port: int = 9401
    audit_path: Path | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ProxyConfig:
        """Read ``LLMCHAOS_PROXY_UPSTREAM``, ``LLMCHAOS_FCP_TOKEN``, the two ports and
        ``LLMCHAOS_BIND_ADDR`` (see ``.env.example``)."""
        env = os.environ if environ is None else environ
        return cls(
            upstream=env.get(UPSTREAM_ENV, DEFAULT_UPSTREAM),
            token=env.get("LLMCHAOS_FCP_TOKEN", ""),
            host=env.get("LLMCHAOS_BIND_ADDR", "127.0.0.1"),
            port=int(env.get("LLMCHAOS_PROXY_PORT", "8080")),
            admin_port=int(env.get("LLMCHAOS_PROXY_FCP_PORT", "9401")),
            audit_path=default_audit_path(env),
        )


@dataclass
class Proxy:
    """A wired proxy: serve ``data`` on the data port and ``admin`` on the admin port."""

    config: ProxyConfig
    data: ProxyApp
    admin: FastAPI
    rules: RuleTable
    metrics: FaultMetrics


def proxy_executors(registry: FaultRegistry | None = None) -> list[type[Fault[FaultParams]]]:
    """The executors of every proxy fault type that has one (api.request_mutation: LC-036)."""
    reg = default_registry() if registry is None else registry
    return [
        reg.load_executor(info.type_name)
        for info in reg.for_injector(Injector.PROXY)
        if info.executor
    ]


def build_proxy(
    config: ProxyConfig,
    *,
    guard: LabGuard | None = None,
    audit: AuditLog | None = None,
    client: httpx.AsyncClient | None = None,
    sleep: Sleep = asyncio.sleep,
    registry: FaultRegistry | None = None,
) -> Proxy:
    """Build the two apps around one rule table and one metrics registry.

    The admin app runs executors inline on the event loop: they only add or remove a rule, and
    the data path reads the table from the same loop, so no lock is needed.
    """
    # One registry for both, so the admin /metrics shows the proxy metrics too.
    fault_metrics = FaultMetrics()
    rules = RuleTable()
    data = ProxyApp(
        config.upstream, rules, ProxyMetrics(fault_metrics.registry), client=client, sleep=sleep
    )
    if audit is None and config.audit_path is not None:
        audit = AuditLog(config.audit_path)
    admin = create_fcp_app(
        FcpServerConfig(
            injector="proxy",
            version=_version(),
            token=config.token,
            guard_target=config.upstream,
        ),
        proxy_executors(registry),
        guard=guard,
        dispatcher=InlineDispatcher(),
        audit=audit,
        metrics=fault_metrics,
        runtime=rules,
    )
    return Proxy(config, data, admin, rules, fault_metrics)


async def serve(config: ProxyConfig) -> None:  # pragma: no cover - runs real servers
    """Serve the data path and the admin API until interrupted.

    ``llmchaos proxy serve`` (LC-015) calls this. Stopping recovers every fault (the admin
    app's lifespan), which releases stalled streams.
    """
    proxy = build_proxy(config)
    servers = [
        uvicorn.Server(uvicorn.Config(app, host=config.host, port=port, log_level="info"))
        for app, port in ((proxy.data, config.port), (proxy.admin, config.admin_port))
    ]
    await asyncio.gather(*(server.serve() for server in servers))
