"""Rules that span the experiment spec (docs/06, "Validation rules (beyond types)").

The Pydantic models check each object on its own; these checks look across the spec: fault
types and params against the registry, injector endpoints, timelines, and what the canary and
the conditions need. Every problem is reported with its field path (camelCase, as in YAML), and
all of them are collected before anything is raised.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from pydantic import ValidationError

from llm_chaos.errors import UnknownFaultTypeError
from llm_chaos.faults.registry import FaultRegistry, Injector
from llm_chaos.spec.canary import Condition, ProbeKind
from llm_chaos.spec.models import Experiment, FaultStep

__all__ = ["Loc", "SpecIssue", "check_experiment"]

Loc = tuple[str | int, ...]

# What a fault's injector needs in spec.targets, and where it is written.
_CONTROL: dict[Injector, tuple[str, str]] = {
    Injector.PROXY: ("proxy", "control"),
    Injector.NODE: ("node", "control"),
    Injector.ENGINE: ("engine", "control"),
    Injector.K8S: ("k8s", ""),
}


@dataclass(frozen=True)
class SpecIssue:
    """One problem in a spec.

    Attributes:
        loc: The field path, with the YAML (camelCase) names.
        message: What is wrong.
        line: The 1-based line in the spec file, when known.
    """

    loc: Loc
    message: str
    line: int | None = None

    @property
    def path(self) -> str:
        """The field path as ``spec.faults.0.ttl``."""
        return ".".join(str(part) for part in self.loc) or "(root)"

    def format(self, source: str | None = None) -> str:
        """Render as ``source:line: path: message`` (the parts that are known)."""
        where = source or ""
        if self.line is not None:
            where = f"{where}:{self.line}" if where else f"line {self.line}"
        prefix = f"{where}: " if where else ""
        return f"{prefix}{self.path}: {self.message}"


def check_experiment(
    exp: Experiment, registry: FaultRegistry
) -> tuple[Experiment, list[SpecIssue]]:
    """Check the cross-field rules and resolve every fault's params.

    Args:
        exp: A structurally valid experiment.
        registry: Where fault types and their params models come from.

    Returns:
        The experiment with each fault's params replaced by the resolved values (defaults
        filled in), and the list of problems (empty when the spec is valid).
    """
    issues: list[SpecIssue] = []
    steps: list[FaultStep] = []
    for index, step in enumerate(exp.spec.faults):
        resolved, step_issues = _check_fault(exp, index, step, registry)
        steps.append(resolved)
        issues.extend(step_issues)
    issues.extend(_check_unique_names(exp))
    issues.extend(_check_canary(exp))
    issues.extend(_check_conditions(exp))
    spec = exp.spec.model_copy(update={"faults": steps})
    return exp.model_copy(update={"spec": spec}), issues


def _check_fault(
    exp: Experiment, index: int, step: FaultStep, registry: FaultRegistry
) -> tuple[FaultStep, list[SpecIssue]]:
    loc: Loc = ("spec", "faults", index)
    issues: list[SpecIssue] = []
    if step.repeat is not None:
        issues.append(SpecIssue((*loc, "repeat"), "repeat needs orchestrator v2 (LC-044)"))
    if step.duration is not None and step.duration > step.ttl:
        issues.append(
            SpecIssue((*loc, "ttl"), "ttl must be at least the fault's duration (the lease)")
        )
    issues.extend(_check_control(exp, loc, step.injector))
    try:
        info = registry.get(step.type)
    except UnknownFaultTypeError as exc:
        issues.append(SpecIssue((*loc, "type"), str(exc)))
        return step, issues
    if step.injector is not info.injector:
        issues.append(
            SpecIssue(
                (*loc, "injector"),
                f"{step.type} is executed by the {info.injector} injector, not {step.injector}",
            )
        )
    if step.ttl > info.max_ttl:
        issues.append(
            SpecIssue((*loc, "ttl"), f"ttl exceeds the max_ttl of {step.type} ({info.max_ttl})")
        )
    try:
        params = info.params_model.model_validate(step.params)
    except ValidationError as exc:
        issues.extend(
            SpecIssue((*loc, "params", *err["loc"]), err["msg"].removeprefix("Value error, "))
            for err in exc.errors()
        )
        return step, issues
    resolved = params.model_dump(mode="json", by_alias=True, exclude_none=True)
    return step.model_copy(update={"params": resolved}), issues


def _check_control(exp: Experiment, loc: Loc, injector: Injector) -> Iterator[SpecIssue]:
    section, field = _CONTROL[injector]
    target = getattr(exp.spec.targets, section)
    present = target is not None and (not field or bool(getattr(target, field)))
    if not present:
        where = f"targets.{section}.{field}" if field else f"targets.{section}"
        yield SpecIssue((*loc, "injector"), f"injector {injector} needs {where}")


def _check_unique_names(exp: Experiment) -> Iterator[SpecIssue]:
    seen: set[str] = set()
    for index, step in enumerate(exp.spec.faults):
        if step.name in seen:
            message = f"duplicate fault name {step.name!r}"
            yield SpecIssue(("spec", "faults", index, "name"), message)
        seen.add(step.name)


def _check_canary(exp: Experiment) -> Iterator[SpecIssue]:
    canary = exp.spec.canary
    if canary is None:
        return
    if canary.via == "proxy" and exp.spec.targets.proxy is None:
        yield SpecIssue(("spec", "canary", "via"), "via proxy needs targets.proxy")
    for index, ref in enumerate(canary.probe_sets):
        if ref.kind is ProbeKind.PREFIX_DIFFERENTIAL and not canary.hot_prefixes:
            yield SpecIssue(
                ("spec", "canary", "probeSets", index, "kind"),
                "prefix_differential probes need canary.hotPrefixes",
            )


def _conditions(exp: Experiment) -> Iterator[tuple[Loc, Condition]]:
    for index, cond in enumerate(exp.spec.steady_state.hypotheses):
        yield ("spec", "steadyState", "hypotheses", index), cond
    for index, cond in enumerate(exp.spec.abort):
        yield ("spec", "abort", index), cond


def _check_conditions(exp: Experiment) -> Iterator[SpecIssue]:
    has_prometheus = exp.spec.targets.prometheus is not None
    for loc, cond in _conditions(exp):
        if cond.promql is not None and not has_prometheus:
            yield SpecIssue((*loc, "promql"), "promql conditions need targets.prometheus")
        if cond.canary is not None and exp.spec.canary is None:
            yield SpecIssue((*loc, "canary"), "canary conditions need a canary section")
    if exp.spec.report.snapshot and not has_prometheus:
        yield SpecIssue(("spec", "report", "snapshot"), "snapshots need targets.prometheus")
