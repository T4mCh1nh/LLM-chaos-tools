"""Tests for scripts/check_layers.py, the import-layering check of LC-001.

Each case writes a small fake ``src/llm_chaos`` tree and checks what the checker
reports, so the rules are exercised without touching the real package.
"""

from __future__ import annotations

import graphlib
from fnmatch import fnmatchcase
from pathlib import Path

import pytest

import check_layers

REPO_SRC = Path(__file__).resolve().parents[2] / "src"

# Modules that some cases import, so `from pkg import name` resolves to a module.
BASE_TREE = {
    "errors.py": "class LLMChaosError(Exception):\n    pass\n",
    "faults/base.py": "",
    "faults/registry.py": "",
    "faults/model/params.py": "",
    "control/server.py": "",
    "safety/guard.py": "",
    "spec/models.py": "",
}


def make_tree(root: Path, files: dict[str, str]) -> Path:
    """Write a fake package; keys are paths relative to ``src/llm_chaos/``."""
    src = root / "src"
    package = src / "llm_chaos"
    for rel, body in {**BASE_TREE, **files}.items():
        path = package / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    for directory in [package, *(p for p in package.rglob("*") if p.is_dir())]:
        (directory / "__init__.py").touch()  # keeps any __init__.py written above
    return src


def problems(tmp_path: Path, files: dict[str, str]) -> list[str]:
    return [v.format() for v in check_layers.check_tree(make_tree(tmp_path, files))]


TORCH_LAZY = "def apply() -> None:\n    import torch\n"


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        pytest.param(
            {"canary/probe.py": "from llm_chaos.control import server\n"},
            "llm_chaos.canary.probe imports llm_chaos.control.server, "
            "but canary may import only: llm_chaos.spec, llm_chaos.observability",
            id="canary-imports-control",
        ),
        pytest.param(
            {"canary/probe.py": "from ..control import server\n"},
            "imports llm_chaos.control.server",
            id="relative-import",
        ),
        pytest.param(
            {"orchestrator/run.py": "import llm_chaos.proxy\n"},
            "imports llm_chaos.proxy",
            id="orchestrator-imports-proxy",
        ),
        pytest.param(
            {"faults/bits.py": "from llm_chaos.safety import guard\n"},
            "faults may import only: nothing",
            id="faults-imports-safety",
        ),
        pytest.param(
            {"spec/models.py": "from llm_chaos.faults import base\n"},
            "imports llm_chaos.faults.base",
            id="spec-imports-fault-base",
        ),
        pytest.param(
            {"errors.py": "from llm_chaos.spec import models\n"},
            "llm_chaos.errors is shared by every package",
            id="shared-module-imports-package",
        ),
        pytest.param(
            {"newpkg/__init__.py": ""},
            "package 'newpkg' has no layering rule",
            id="unknown-package",
        ),
        pytest.param(
            {"faults/model/kv.py": "import torch\n"},
            "imports torch at module level",
            id="torch-eager",
        ),
        pytest.param(
            {"faults/model/kv.py": "try:\n    import torch\nexcept ImportError:\n    pass\n"},
            "imports torch at module level",
            id="torch-eager-in-try",
        ),
        pytest.param(
            {"faults/model/kv.py": "class Executor:\n    import torch\n"},
            "imports torch at module level",
            id="torch-eager-in-class-body",
        ),
        pytest.param(
            {"faults/model/kv.py": "if TYPE_CHECKING:\n    pass\nelse:\n    import torch\n"},
            "imports torch at module level",
            id="torch-in-type-checking-else",
        ),
        pytest.param(
            {"faults/model/params.py": TORCH_LAZY},
            "imports torch, which is not allowed there (allowed: numpy)",
            id="torch-in-params",
        ),
        pytest.param(
            {"control/server.py": TORCH_LAZY},
            "llm_chaos.control.server imports torch, which is not allowed there",
            id="torch-in-control",
        ),
        pytest.param(
            {"orchestrator/run.py": "def go() -> None:\n    import vllm\n"},
            "imports vllm, which is not allowed there (allowed: none)",
            id="vllm-in-control-plane",
        ),
        pytest.param(
            {"loadgen/runner.py": "from fastapi import FastAPI\n"},
            "imports fastapi, which is not allowed there (allowed: httpx)",
            id="fastapi-in-loadgen",
        ),
        pytest.param(
            {"k8s/actuator.py": "import kubernetes.client\n"},
            "imports kubernetes at module level",
            id="kubernetes-eager",
        ),
    ],
)
def test_reports_violation(tmp_path: Path, files: dict[str, str], expected: str) -> None:
    found = problems(tmp_path, files)

    assert len(found) == 1, found
    assert expected in found[0]


@pytest.mark.parametrize(
    "files",
    [
        pytest.param(
            {
                "spec/models.py": "from llm_chaos.faults import registry\n"
                "from llm_chaos.faults.model import params\n"
                "import pydantic\nimport yaml\n"
            },
            id="spec-imports-registry-and-params",
        ),
        pytest.param({"faults/model/kv.py": TORCH_LAZY}, id="torch-lazy-in-executor"),
        pytest.param(
            {
                "faults/model/kv.py": "from typing import TYPE_CHECKING\n"
                "if TYPE_CHECKING:\n    import torch\n"
            },
            id="torch-under-type-checking",
        ),
        pytest.param(
            {"canary/probe.py": "from llm_chaos.errors import LLMChaosError\nimport llm_chaos\n"},
            id="shared-modules-everywhere",
        ),
        pytest.param(
            {"canary/a.py": "from . import b\nfrom .b import thing\n", "canary/b.py": ""},
            id="same-package-relative",
        ),
        pytest.param(
            {
                "control/app.py": "import fastapi\nimport uvicorn\nimport httpx\n"
                "from starlette.responses import JSONResponse\n"
                "from llm_chaos.faults import registry\nfrom llm_chaos.safety import guard\n"
            },
            id="control-web-stack",
        ),
        pytest.param({"node_agent/hog.py": TORCH_LAZY}, id="torch-in-hog-subprocess"),
        pytest.param(
            {
                "integrations/vllm/plugin.py": "from llm_chaos.control import server\n"
                "def register() -> None:\n    import torch\n    import vllm\n"
            },
            id="engine-plugin",
        ),
        pytest.param(
            {
                "cli/main.py": "import llm_chaos.orchestrator\nimport llm_chaos.proxy\n"
                "from llm_chaos.faults import base\n"
            },
            id="cli-wires-everything",
        ),
        pytest.param(
            {"canary/service.py": "from fastapi import FastAPI\nimport httpx\nimport numpy\n"},
            id="canary-service",
        ),
    ],
)
def test_allows_valid_imports(tmp_path: Path, files: dict[str, str]) -> None:
    assert problems(tmp_path, files) == []


def test_reports_path_and_line(tmp_path: Path) -> None:
    files = {"loadgen/source.py": '"""Doc."""\n\nimport httpx\nimport fastapi\n'}

    assert problems(tmp_path, files) == [
        "src/llm_chaos/loadgen/source.py:4: llm_chaos.loadgen.source imports fastapi, "
        "which is not allowed there (allowed: httpx)"
    ]


def test_repository_tree_follows_the_rules() -> None:
    assert check_layers.check_tree(REPO_SRC) == []


def test_every_package_has_a_heavy_deps_rule() -> None:
    missing = [
        p
        for p in check_layers.ALLOWED_INTERNAL
        if f"llm_chaos.{p}" not in check_layers.ALLOWED_HEAVY
    ]

    assert missing == []


def test_package_graph_has_no_cycles() -> None:
    """AGENTS.md §8.8: no import cycles. The allowed edges must form a DAG."""
    packages = check_layers.ALLOWED_INTERNAL
    graph = {
        source: {
            target
            for target in packages
            if target != source
            and any(
                fnmatchcase(f"llm_chaos.{target}", pattern)
                or pattern.startswith(f"llm_chaos.{target}.")
                for pattern in patterns
            )
        }
        for source, patterns in packages.items()
    }

    order = list(graphlib.TopologicalSorter(graph).static_order())  # CycleError on a cycle

    assert set(order) == set(packages)
    assert graph["cli"] == set(packages) - {"cli"}
    assert graph["spec"] == {"faults"}


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clean = make_tree(tmp_path / "clean", {})
    dirty = make_tree(
        tmp_path / "dirty", {"report/html.py": "from llm_chaos.control import server\n"}
    )

    assert check_layers.main(["--src", str(clean)]) == 0
    assert "Layering OK" in capsys.readouterr().out
    assert check_layers.main(["--src", str(dirty)]) == 1
    assert "src/llm_chaos/report/html.py:1:" in capsys.readouterr().out
    assert check_layers.main(["--src", str(tmp_path / "missing")]) == 2
