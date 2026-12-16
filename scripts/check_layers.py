"""Check that imports inside src/llm_chaos follow the layering rules.

The contract is the table "Layering rules" in docs/03-architecture.md. This script
mirrors it in ALLOWED_INTERNAL and ALLOWED_HEAVY: change the doc and this file in the
same PR. Standard library only, so it runs before `uv sync` has anything to offer.

What it checks, for every module under src/llm_chaos:

* imports of other llm_chaos packages follow the "May import" column;
* imports of the restricted third-party packages in HEAVY follow the "Heavy deps
  allowed" column;
* torch, vllm and kubernetes are imported lazily: inside a function body or under
  ``if TYPE_CHECKING:``, never at module level.

Usage:
    uv run python scripts/check_layers.py              # check src/
    uv run python scripts/check_layers.py --src DIR    # check another source root

Exit status: 0 when every import is allowed, 1 on a violation, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "llm_chaos"
DOC_REF = "docs/03-architecture.md#layering-rules"

# Modules that every package may import. They must not import any package themselves.
# errors.py holds LLMChaosError and the shared errors (LC-013, LC-011); durations.py holds the
# Duration type that fault params, the spec and FCP payloads share (LC-011).
SHARED = frozenset({PACKAGE, f"{PACKAGE}.errors", f"{PACKAGE}.durations"})


def _pkg(name: str) -> tuple[str, str]:
    """Return the patterns that match a whole package and everything under it."""
    return (f"{PACKAGE}.{name}", f"{PACKAGE}.{name}.*")


_INJECTOR_DEPS = (*_pkg("control"), *_pkg("safety"), *_pkg("faults"), *_pkg("observability"))

# "May import" column: package -> fnmatch patterns over dotted module names.
# Imports inside the same package and imports of SHARED modules are always allowed.
ALLOWED_INTERNAL: dict[str, tuple[str, ...]] = {
    "spec": (f"{PACKAGE}.faults.registry", f"{PACKAGE}.faults.*.params"),
    "faults": (),
    "safety": (),
    "observability": (),
    "control": (*_pkg("faults"), *_pkg("safety"), *_pkg("observability")),
    "proxy": _INJECTOR_DEPS,
    "node_agent": _INJECTOR_DEPS,
    "integrations": _INJECTOR_DEPS,
    "canary": (*_pkg("spec"), *_pkg("observability")),
    "loadgen": (*_pkg("spec"), *_pkg("observability")),
    "k8s": (*_pkg("control"), *_pkg("safety"), *_pkg("faults")),
    "report": (*_pkg("spec"), *_pkg("observability")),
    "orchestrator": (
        *_pkg("spec"),
        *_pkg("control"),
        *_pkg("safety"),
        *_pkg("canary"),
        *_pkg("loadgen"),
        *_pkg("observability"),
        *_pkg("k8s"),
        *_pkg("report"),
    ),
    "cli": (f"{PACKAGE}.*",),
}

# Third-party packages whose use the table restricts. Anything else (the standard
# library, pydantic, yaml, typer, rich, ...) is allowed everywhere.
WEB = frozenset({"fastapi", "starlette", "uvicorn"})  # the doc's "fastapi" means this stack
LAZY_ONLY = frozenset({"torch", "vllm", "kubernetes"})
HEAVY = frozenset({"numpy", "httpx", "prometheus_client"} | WEB | LAZY_ONLY)

# "Heavy deps allowed" column: module prefix -> allowed HEAVY packages.
# The longest prefix that matches a module wins.
ALLOWED_HEAVY: dict[str, frozenset[str]] = {
    PACKAGE: frozenset(),
    f"{PACKAGE}.spec": frozenset(),
    f"{PACKAGE}.faults": frozenset({"numpy"}),
    f"{PACKAGE}.faults.model": frozenset({"numpy", "torch"}),
    f"{PACKAGE}.faults.model.params": frozenset({"numpy"}),
    f"{PACKAGE}.faults.comm": frozenset({"numpy", "torch"}),
    f"{PACKAGE}.faults.comm.params": frozenset({"numpy"}),
    f"{PACKAGE}.safety": frozenset(),
    f"{PACKAGE}.observability": frozenset({"prometheus_client", "httpx"}),
    f"{PACKAGE}.control": WEB | {"httpx"},
    f"{PACKAGE}.proxy": WEB | {"httpx"},
    f"{PACKAGE}.node_agent": WEB,
    # TODO(LC-022): confirm the module that runs the GPU hog subprocess.
    f"{PACKAGE}.node_agent.hog": WEB | {"torch"},
    f"{PACKAGE}.integrations": frozenset({"torch", "vllm"}),
    f"{PACKAGE}.canary": WEB | {"httpx", "numpy"},  # fastapi: the canary service (LC-019)
    f"{PACKAGE}.loadgen": frozenset({"httpx"}),
    f"{PACKAGE}.k8s": frozenset({"kubernetes"}),
    f"{PACKAGE}.report": frozenset(),
    f"{PACKAGE}.orchestrator": frozenset(),
    f"{PACKAGE}.cli": frozenset(),
}


@dataclass(frozen=True)
class Violation:
    """One import that breaks the layering rules."""

    path: str
    line: int
    message: str

    def format(self) -> str:
        """Render as ``path:line: message``, which editors and CI logs can link."""
        return f"{self.path}:{self.line}: {self.message}"


@dataclass(frozen=True)
class _ImportRef:
    target: str
    line: int
    lazy: bool


def module_name(src: Path, path: Path) -> str:
    """Return the dotted module name of ``path``, a .py file under ``src``."""
    parts = list(path.relative_to(src).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _is_type_checking(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


def _import_nodes(
    nodes: Iterable[ast.AST], lazy: bool
) -> Iterator[tuple[ast.Import | ast.ImportFrom, bool]]:
    """Yield every import statement with whether it runs only after module import."""
    for node in nodes:
        if isinstance(node, ast.Import | ast.ImportFrom):
            yield node, lazy
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield from _import_nodes(node.body, lazy=True)
        elif isinstance(node, ast.If) and _is_type_checking(node.test):
            yield from _import_nodes(node.body, lazy=True)
            yield from _import_nodes(node.orelse, lazy=lazy)
        else:
            # Class bodies, try/except, with and module-level if blocks run at import time.
            yield from _import_nodes(ast.iter_child_nodes(node), lazy)


def _from_base(module: str, is_package: bool, node: ast.ImportFrom) -> str:
    """Resolve the module part of a ``from ... import`` statement to an absolute name."""
    if node.level == 0:
        return node.module or ""
    parts = module.split(".") if is_package else module.split(".")[:-1]
    parts = parts[: len(parts) - (node.level - 1)]
    if node.module:
        parts.extend(node.module.split("."))
    return ".".join(parts)


def collect_imports(
    tree: ast.Module, module: str, is_package: bool, known: frozenset[str]
) -> list[_ImportRef]:
    """List the modules a source file imports, resolved to absolute dotted names.

    ``from pkg import name`` resolves to ``pkg.name`` when that is a module in
    ``known``, and to ``pkg`` otherwise (``name`` is then an attribute of ``pkg``).
    """
    refs: list[_ImportRef] = []
    for node, lazy in _import_nodes(tree.body, lazy=False):
        if isinstance(node, ast.Import):
            refs.extend(_ImportRef(alias.name, node.lineno, lazy) for alias in node.names)
            continue
        base = _from_base(module, is_package, node)
        targets: list[str] = []
        for alias in node.names:
            candidate = f"{base}.{alias.name}"
            target = candidate if candidate in known else base
            if target not in targets:
                targets.append(target)
        refs.extend(_ImportRef(target, node.lineno, lazy) for target in targets)
    return refs


def _describe(patterns: tuple[str, ...]) -> str:
    shown = [p for p in patterns if not (p.endswith(".*") and p[:-2] in patterns)]
    return ", ".join(shown) if shown else "nothing"


def _allowed_heavy(module: str) -> frozenset[str]:
    matches = [p for p in ALLOWED_HEAVY if module == p or module.startswith(p + ".")]
    return ALLOWED_HEAVY[max(matches, key=len)] if matches else frozenset()


def _internal_problem(module: str, target: str) -> str | None:
    if target in SHARED:
        return None
    if module in SHARED:
        return f"{module} is shared by every package, so it must not import {target}"
    package = module.split(".")[1]
    if target.split(".")[1] == package:
        return None
    allowed = ALLOWED_INTERNAL[package]
    if any(fnmatchcase(target, pattern) for pattern in allowed):
        return None
    return f"{module} imports {target}, but {package} may import only: {_describe(allowed)}"


def _heavy_problem(module: str, top: str, lazy: bool) -> str | None:
    allowed = _allowed_heavy(module)
    if top not in allowed:
        listed = ", ".join(sorted(allowed)) or "none"
        return f"{module} imports {top}, which is not allowed there (allowed: {listed})"
    if top in LAZY_ONLY and not lazy:
        return f"{module} imports {top} at module level; import it inside the function using it"
    return None


def check_module(path: Path, display: str, module: str, known: frozenset[str]) -> list[Violation]:
    """Check one source file and return its violations."""
    if module not in SHARED and module.split(".")[1] not in ALLOWED_INTERNAL:
        package = module.split(".")[1]
        return [
            Violation(
                display,
                1,
                f"package {package!r} has no layering rule: add it to the table in "
                f"{DOC_REF} and to scripts/check_layers.py",
            )
        ]
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    is_package = path.name == "__init__.py"
    violations: list[Violation] = []
    for ref in collect_imports(tree, module, is_package, known):
        top = ref.target.split(".")[0]
        if top == PACKAGE:
            problem = _internal_problem(module, ref.target)
        elif top in HEAVY:
            problem = _heavy_problem(module, top, ref.lazy)
        else:
            problem = None
        if problem:
            violations.append(Violation(display, ref.line, problem))
    return violations


def check_tree(src: Path) -> list[Violation]:
    """Check every module of the ``llm_chaos`` package found under ``src``."""
    files = sorted((src / PACKAGE).rglob("*.py"))
    modules = {path: module_name(src, path) for path in files}
    known = frozenset(modules.values())
    violations: list[Violation] = []
    for path, module in modules.items():
        display = path.relative_to(src.parent).as_posix()
        violations.extend(check_module(path, display, module, known))
    return violations


def main(argv: Sequence[str] | None = None) -> int:
    """Run the check from the command line and return the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--src", type=Path, default=ROOT / "src", help="source root")
    args = parser.parse_args(argv)
    src: Path = args.src.resolve()
    if not (src / PACKAGE).is_dir():
        print(f"error: no {PACKAGE} package under {src}", file=sys.stderr)
        return 2
    violations = check_tree(src)
    for violation in violations:
        print(violation.format())
    if violations:
        print(f"\n{len(violations)} layering violation(s). Rules: {DOC_REF}", file=sys.stderr)
        return 1
    count = sum(1 for _ in (src / PACKAGE).rglob("*.py"))
    print(f"Layering OK: {count} modules checked against {DOC_REF}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
