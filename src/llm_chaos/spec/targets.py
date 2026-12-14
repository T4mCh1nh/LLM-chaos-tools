"""``spec.targets``: where the engine, the injectors and the monitoring live (docs/06)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from llm_chaos.spec.base import HttpUrlStr, SpecModel

__all__ = [
    "EngineTarget",
    "GrafanaTarget",
    "K8sTarget",
    "NodeTarget",
    "PrometheusTarget",
    "ProxyTarget",
    "Targets",
]


class EngineTarget(SpecModel):
    """The serving engine and, for model and comm faults, its plugin FCP endpoints."""

    kind: Literal["vllm"] = "vllm"
    base_url: HttpUrlStr
    model: str = Field(min_length=1)
    control: list[HttpUrlStr] = Field(
        default_factory=list, description="Engine plugin FCP endpoints, one per rank, in order."
    )


class ProxyTarget(SpecModel):
    """The gateway proxy: its data URL and its FCP admin endpoint."""

    base_url: HttpUrlStr
    control: HttpUrlStr | None = None


class NodeTarget(SpecModel):
    """The node agent FCP endpoint, for infra and gpu faults."""

    control: HttpUrlStr


class K8sTarget(SpecModel):
    """The namespace and pod selector for ``infra.pod_kill``."""

    namespace: str = Field(min_length=1)
    selector: str = Field(min_length=1)


class PrometheusTarget(SpecModel):
    """The Prometheus server used by ``promql`` conditions and report snapshots."""

    url: HttpUrlStr


class GrafanaTarget(SpecModel):
    """Grafana, for annotations (needs ``GRAFANA_API_TOKEN``)."""

    url: HttpUrlStr
    annotate: bool = False


class Targets(SpecModel):
    """Every endpoint an experiment talks to. Each host must pass the lab guard at PRECHECK."""

    engine: EngineTarget
    proxy: ProxyTarget | None = None
    node: NodeTarget | None = None
    k8s: K8sTarget | None = None
    prometheus: PrometheusTarget | None = None
    grafana: GrafanaTarget | None = None
