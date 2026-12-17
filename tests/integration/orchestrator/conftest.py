"""A fake engine, the real proxy (data + FCP admin) and Prometheus, all in-process.

Every HTTP call of the orchestrator goes through one :class:`Router` transport that sends each
host to its ASGI app, so a test can also take a host down (the controller loses its network).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from fakes.fake_engine import FakeEngine, create_fake_engine
from llm_chaos.canary import CanaryRunner, ProbeResult
from llm_chaos.control import FcpClient
from llm_chaos.observability.health import check_health
from llm_chaos.observability.prometheus import PrometheusClient
from llm_chaos.orchestrator import Connectors, Orchestrator, OrchestratorConfig
from llm_chaos.proxy import Proxy, ProxyConfig, build_proxy
from llm_chaos.safety import AuditLog, LabGuard
from llm_chaos.spec import CanarySpec, Experiment, parse_experiment

TOKEN = "test-token"
LAB_ENV = {
    "LLMCHAOS_LAB_MODE": "1",
    "LLMCHAOS_ALLOWED_TARGETS": "engine.test,proxy.test,admin.test,prom.test",
}
GOLDEN = [
    {
        "id": f"sum-{a}-{b}",
        "kind": "golden_exact",
        "messages": [{"role": "user", "content": f"What is {a} + {b}?"}],
        "expected": str(a + b),
        "match": "exact_stripped",
        "maxTokens": 8,
    }
    for a, b in ((2, 3), (10, 20), (7, 8))
]


class Router(httpx.AsyncBaseTransport):
    """Sends each request to the transport of its host. Hosts in ``down`` refuse connections.

    Attributes:
        log: ``(method, host, path)`` of every request that reached an app.
    """

    def __init__(self, apps: dict[str, httpx.AsyncBaseTransport]) -> None:
        self.apps = apps
        self.down: set[str] = set()
        self.log: list[tuple[str, str, str]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host in self.down or host not in self.apps:
            raise httpx.ConnectError(f"{host} is unreachable", request=request)
        self.log.append((request.method, host, request.url.path))
        return await self.apps[host].handle_async_request(request)

    def calls(self, method: str, host: str, prefix: str) -> int:
        return sum(1 for m, h, p in self.log if m == method and h == host and p.startswith(prefix))


@dataclass
class Prometheus:
    """A fake Prometheus: ``values[query]`` is what an instant query returns (None = no data),
    or a function called at every query."""

    values: dict[str, float | Callable[[], float | None] | None] = field(default_factory=dict)

    def handle(self, request: httpx.Request) -> httpx.Response:
        value = self.values.get(request.url.params["query"])
        if callable(value):
            value = value()
        result = [] if value is None else [{"metric": {}, "value": [0, str(value)]}]
        data = {"resultType": "vector", "result": result}
        return httpx.Response(200, json={"status": "success", "data": data})


@dataclass
class Lab:
    """One test's world."""

    engine: FakeEngine
    proxy: Proxy
    router: Router
    prometheus: Prometheus
    orchestrator: Orchestrator
    runs: Path
    audit: Path
    probe_file: Path
    clients: list[httpx.AsyncClient]

    def experiment(self, **changes: Any) -> Experiment:
        return parse_experiment(experiment_data(self.probe_file, **changes))

    @property
    def fault_active(self) -> bool:
        return bool(self.proxy.rules.rules)

    def admin(self) -> FcpClient:
        return FcpClient("http://admin.test", TOKEN, transport=self.router, retries=0)


def experiment_data(probe_file: Path, **changes: Any) -> dict[str, Any]:
    """A small 00-smoke-like experiment: ~0.3 s of steady state, one 0.3 s api.latency fault."""
    spec: dict[str, Any] = {
        "seed": 42,
        "targets": {
            "engine": {"baseUrl": "http://engine.test", "model": "fake-model"},
            "proxy": {"baseUrl": "http://proxy.test", "control": "http://admin.test"},
            "prometheus": {"url": "http://prom.test"},
        },
        "canary": {
            "mode": "embedded",
            "via": "proxy",
            "probeSets": [{"ref": str(probe_file), "kind": "golden_exact", "interval": "50ms"}],
            "detectors": [
                {
                    "name": "golden-pass",
                    "kind": "threshold",
                    "signal": "pass_ratio",
                    "params": {"below": 0.9},
                }
            ],
        },
        "steadyState": {
            "duration": "400ms",
            "evalInterval": "50ms",
            "hypotheses": [
                {"name": "canary-healthy", "canary": "pass_ratio", "op": ">=", "value": 0.95}
            ],
        },
        "faults": [
            {
                "name": "slow-gateway",
                "type": "api.latency",
                "injector": "proxy",
                "start": "0s",
                "duration": "300ms",
                "ttl": "5s",
                "params": {"delay": "10ms", "probability": 1.0},
            }
        ],
        "recovery": {"verify": "2s"},
    }
    for key, value in changes.items():
        spec[key] = value
    return {
        "apiVersion": "llmchaos.dev/v1alpha1",
        "kind": "Experiment",
        "metadata": {"name": "smoke-test"},
        "spec": spec,
    }


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


@pytest.fixture
async def make_lab(tmp_path: Path) -> AsyncIterator[Callable[..., Lab]]:
    clients: list[httpx.AsyncClient] = []

    def build(*, dry_run: bool = False) -> Lab:
        engine = FakeEngine(model="fake-model", seed=3)
        engine_app = create_fake_engine(engine)
        upstream = httpx.AsyncClient(transport=httpx.ASGITransport(app=engine_app))
        clients.append(upstream)
        proxy = build_proxy(
            ProxyConfig(upstream="http://engine.test", token=TOKEN),
            guard=LabGuard(LAB_ENV),
            audit=AuditLog(tmp_path / "proxy-audit.jsonl", fsync=False),
            client=upstream,
        )
        prometheus = Prometheus()
        router = Router(
            {
                "engine.test": httpx.ASGITransport(app=engine_app),
                "proxy.test": httpx.ASGITransport(app=proxy.data),
                "admin.test": httpx.ASGITransport(app=proxy.admin),
                "prom.test": httpx.MockTransport(prometheus.handle),
            }
        )

        def canary(
            spec: CanarySpec,
            *,
            base_url: str,
            model: str,
            seed: int,
            base_dir: Path,
            on_result: Callable[[ProbeResult], None],
        ) -> CanaryRunner:
            client = httpx.AsyncClient(transport=router, base_url=base_url)
            clients.append(client)
            return CanaryRunner(
                spec,
                base_url=base_url,
                model=model,
                seed=seed,
                base_dir=base_dir,
                on_result=on_result,
                client=client,
                window=timedelta(milliseconds=300),
            )

        health_client = httpx.AsyncClient(transport=router)
        clients.append(health_client)

        async def status(url: str) -> Any:
            raise AssertionError("no external canary in these tests")

        connectors = Connectors(
            fcp=lambda url, token: FcpClient(url, token, transport=router, retries=0),
            canary=canary,
            prometheus=lambda url: PrometheusClient(url, transport=router),
            canary_status=status,
            health=lambda url: check_health(url, client=health_client),
        )
        runs = tmp_path / "runs"
        audit = runs / "audit.jsonl"
        orchestrator = Orchestrator(
            OrchestratorConfig(runs_dir=runs, fcp_token=TOKEN, dry_run=dry_run, audit_path=audit),
            guard=LabGuard(LAB_ENV),
            connectors=connectors,
        )
        probe_file = tmp_path / "golden.jsonl"
        probe_file.write_text("\n".join(json.dumps(r) for r in GOLDEN) + "\n", "utf-8")
        return Lab(
            engine, proxy, router, prometheus, orchestrator, runs, audit, probe_file, clients
        )

    yield build
    for client in clients:
        await client.aclose()


@pytest.fixture
def lab(make_lab: Callable[..., Lab]) -> Lab:
    return make_lab()
