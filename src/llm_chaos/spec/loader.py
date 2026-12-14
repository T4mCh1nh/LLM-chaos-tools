"""Load, validate, resolve and dump experiment specs; export the JSON Schema.

Errors name every problem with its field path and, when the spec came from a file, its line:

    experiments/x.yaml:31: spec.faults.0.ttl: ttl must be at least the fault's duration
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from llm_chaos.errors import SpecError
from llm_chaos.faults.registry import FaultRegistry, default_registry
from llm_chaos.spec.checks import Loc, SpecIssue, check_experiment
from llm_chaos.spec.models import API_VERSION, Experiment

__all__ = [
    "SCHEMA_ID",
    "InvalidSpecError",
    "dump_resolved",
    "export_json_schema",
    "load_experiment",
    "parse_experiment",
]

SCHEMA_ID = "https://llmchaos.dev/schema/experiment.v1alpha1.json"

SeedFactory = Callable[[], int]


class InvalidSpecError(SpecError):
    """An experiment spec failed validation.

    Attributes:
        issues: Every problem found, in document order where known.
        source: The file the spec came from, if any.
    """

    def __init__(self, issues: list[SpecIssue], source: str | None = None) -> None:
        self.issues = issues
        self.source = source
        head = f"invalid experiment spec{f' {source}' if source else ''}"
        lines = [issue.format(source) for issue in issues]
        super().__init__("\n".join([f"{head} ({len(issues)} problem(s)):", *lines]))


def _new_seed() -> int:
    # OS entropy, not global random state; the seed is recorded in the resolved spec.
    return secrets.randbelow(2**31)


def parse_experiment(
    data: Mapping[str, object],
    *,
    registry: FaultRegistry | None = None,
    seed_factory: SeedFactory | None = None,
) -> Experiment:
    """Validate a spec already read into Python objects and resolve its defaults.

    Args:
        data: The parsed YAML or JSON document.
        registry: Fault types to validate against. Defaults to :func:`default_registry`.
        seed_factory: Makes the seed when the spec has none. Defaults to OS entropy.

    Returns:
        The resolved experiment: fault params with defaults, and a seed.

    Raises:
        InvalidSpecError: With every problem and its field path.
    """
    return _parse(data, registry, seed_factory, None)


def load_experiment(
    path: Path,
    *,
    registry: FaultRegistry | None = None,
    seed_factory: SeedFactory | None = None,
) -> Experiment:
    """Read, validate and resolve an experiment file.

    Raises:
        InvalidSpecError: With every problem, its field path and its line in the file.
        SpecError: If the file cannot be read or is not a YAML mapping.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SpecError(f"cannot read experiment spec {path}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise SpecError(f"{path}: not valid YAML: {exc}") from exc
    if not isinstance(data, Mapping):
        raise SpecError(f"{path}: an experiment spec must be a YAML mapping")
    return _parse(data, registry, seed_factory, (str(path), root))


def _parse(
    data: Mapping[str, object],
    registry: FaultRegistry | None,
    seed_factory: SeedFactory | None,
    origin: tuple[str, yaml.Node | None] | None,
) -> Experiment:
    source, root = origin if origin else (None, None)
    try:
        exp = Experiment.model_validate(data)
    except ValidationError as exc:
        issues = [SpecIssue(tuple(err["loc"]), _message(err["msg"])) for err in exc.errors()]
        raise InvalidSpecError(_with_lines(issues, root), source) from None
    exp, issues = check_experiment(exp, registry or default_registry())
    if issues:
        raise InvalidSpecError(_with_lines(issues, root), source)
    if exp.spec.seed is None:
        seed = (seed_factory or _new_seed)()
        exp = exp.model_copy(update={"spec": exp.spec.model_copy(update={"seed": seed})})
    return exp


def dump_resolved(exp: Experiment) -> str:
    """Write the resolved spec as YAML: what goes into ``spec.resolved.yaml`` in a run.

    Loading the result with :func:`parse_experiment` gives back an equal experiment.
    """
    data = exp.model_dump(mode="json", by_alias=True, exclude_none=True)
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def export_json_schema() -> dict[str, Any]:
    """Return the JSON Schema of the spec, as written to docs/schema/experiment.v1alpha1.json.

    Fault params are a free-form object here; they are checked against the registry when a
    spec is parsed, so third-party fault types work without a new schema.
    """
    schema = Experiment.model_json_schema(by_alias=True, mode="validation")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        "title": f"LLM-Chaos experiment ({API_VERSION})",
        **{k: v for k, v in schema.items() if k != "title"},
    }


def _message(msg: str) -> str:
    # Pydantic prefixes the messages of our own validators; the field path already says where.
    return msg.removeprefix("Value error, ")


def _with_lines(issues: list[SpecIssue], root: yaml.Node | None) -> list[SpecIssue]:
    if root is None:
        return issues
    located = [SpecIssue(i.loc, i.message, _line_of(root, i.loc)) for i in issues]
    return sorted(located, key=lambda i: (i.line or 0, i.path))


def _line_of(root: yaml.Node, loc: Loc) -> int | None:
    """Find the line of the deepest node on ``loc`` that exists in the YAML document.

    Parts that are not in the document (a union tag, a missing field) are skipped, so the
    line points at the closest enclosing object.
    """
    node = root
    for part in loc:
        child = _child(node, part)
        if child is not None:
            node = child
    return node.start_mark.line + 1


def _child(node: yaml.Node, part: str | int) -> yaml.Node | None:
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            if isinstance(key, yaml.ScalarNode) and key.value == str(part):
                return value  # type: ignore[no-any-return]
    elif isinstance(node, yaml.SequenceNode) and isinstance(part, int) and part < len(node.value):
        return node.value[part]  # type: ignore[no-any-return]
    return None
