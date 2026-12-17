"""Resolve where each fault goes, refuse what v1 cannot run, and guard every target host."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from llm_chaos.orchestrator.errors import UnsupportedSpecError
from llm_chaos.safety import InjectorEndpoint, InjectorKind, LabGuard
from llm_chaos.spec import Experiment

__all__ = ["TargetsFile", "check_supported", "guard_targets", "injector_endpoints", "injector_url"]

# Injector values of the spec (faults.base.Injector, which orchestrator may not import).
_LATER_INJECTORS = {"engine": "LC-030", "k8s": "LC-041"}
_LATER_ACTIONS = {"reset_prefix_cache": "LC-033", "restart_engine": "no card yet"}


class TargetsFile(BaseModel):
    """``targets.json``: the injectors this run talks to, written before any inject so that
    ``llmchaos panic`` can reach them even if the controller dies."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, frozen=True)

    experiment: str
    run_id: str
    injectors: list[InjectorEndpoint]


def check_supported(exp: Experiment) -> None:
    """Refuse a valid spec that asks for what orchestrator v1 cannot run.

    Raises:
        UnsupportedSpecError: Lists every unsupported feature with its card.
    """
    problems: list[str] = []
    for step in exp.spec.faults:
        if step.injector in _LATER_INJECTORS:
            card = _LATER_INJECTORS[step.injector]
            problems.append(f"faults.{step.name}: injector {step.injector} comes with {card}")
    for action in exp.spec.recovery.actions:
        card = _LATER_ACTIONS[action]
        problems.append(f"recovery.actions: {action} is not supported yet ({card})")
    if problems:
        raise UnsupportedSpecError("orchestrator v1 cannot run this spec:\n" + "\n".join(problems))


def injector_url(exp: Experiment, injector: str) -> str:
    """The FCP base URL of ``injector``. The spec checks already made sure it is set."""
    targets = exp.spec.targets
    if injector == "proxy" and targets.proxy is not None and targets.proxy.control:
        return targets.proxy.control
    if injector == "node" and targets.node is not None:
        return targets.node.control
    raise UnsupportedSpecError(f"no FCP endpoint for injector {injector}")


def injector_endpoints(exp: Experiment) -> list[InjectorEndpoint]:
    """One endpoint per injector the faults use, in first-use order."""
    endpoints: dict[str, InjectorEndpoint] = {}
    for step in exp.spec.faults:
        if step.injector not in endpoints:
            endpoints[step.injector] = InjectorEndpoint(
                name=step.injector.value,
                kind=InjectorKind(step.injector.value),
                url=injector_url(exp, step.injector),
            )
    return list(endpoints.values())


def guard_targets(exp: Experiment, guard: LabGuard) -> None:
    """Check every host the experiment talks to against the lab guard (docs/06, "targets").

    Raises:
        GuardRefusedError: The first host the guard refuses.
    """
    t = exp.spec.targets
    urls = [t.engine.base_url, *t.engine.control]
    if t.proxy is not None:
        urls += [t.proxy.base_url, *([t.proxy.control] if t.proxy.control else [])]
    if t.node is not None:
        urls.append(t.node.control)
    if t.prometheus is not None:
        urls.append(t.prometheus.url)
    canary = exp.spec.canary
    if canary is not None and canary.url is not None:
        urls.append(canary.url)
    for url in dict.fromkeys(urls):
        guard.check(url)
