"""Smoke test: every module of llm_chaos imports on a CPU-only machine (LC-001).

Importing a module must never pull in torch, vllm or kubernetes: those are imported
lazily, inside the functions that need them (AGENTS.md §7). This test checks that at
runtime, while scripts/check_layers.py checks it statically.
"""

from __future__ import annotations

import importlib
import pkgutil
import sys

import pytest

import llm_chaos

LAZY_ONLY = ("torch", "vllm", "kubernetes")
MODULES = sorted(
    info.name for info in pkgutil.walk_packages(llm_chaos.__path__, prefix="llm_chaos.")
)


def test_walk_finds_the_documented_packages() -> None:
    expected = {"llm_chaos.spec", "llm_chaos.faults", "llm_chaos.control", "llm_chaos.cli"}
    assert expected <= set(MODULES)


@pytest.mark.parametrize("name", MODULES)
def test_module_imports_without_heavy_dependencies(name: str) -> None:
    module = importlib.import_module(name)

    assert module.__name__ == name
    loaded = [dep for dep in LAZY_ONLY if dep in sys.modules]
    assert loaded == [], f"importing {name} loaded {loaded}"
