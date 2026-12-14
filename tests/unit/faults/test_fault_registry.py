"""Fault registry (LC-011): catalog coverage, lookups, lazy executors, entry-point discovery."""

from __future__ import annotations

import re
import sys
import textwrap
from collections.abc import Iterator
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from pydantic import ValidationError

from llm_chaos.errors import FaultError, UnknownFaultTypeError
from llm_chaos.faults.base import FaultParams, FaultTypeInfo, Injector
from llm_chaos.faults.registry import (
    ENTRY_POINT_GROUP,
    FaultRegistry,
    builtin_fault_types,
    default_registry,
)

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / "docs" / "04-fault-catalog.md"
_ROW = re.compile(r"^\| (F-[A-Z]+-\d\d) \| `([a-z]+\.[a-z_]+)` \| ([^|]+) \|", re.MULTILINE)
_INJECTOR_WORD = {"proxy": "proxy", "node": "node agent", "engine": "engine plugin", "k8s": "k8s"}


def _catalog() -> dict[str, tuple[str, str]]:
    return {m[2]: (m[1], m[3].strip()) for m in _ROW.finditer(CATALOG.read_text("utf-8"))}


def test_every_catalog_type_is_registered_with_its_id_and_injector() -> None:
    catalog = _catalog()
    assert len(catalog) == 18
    registry = FaultRegistry(builtin_fault_types())
    assert set(registry.names()) == set(catalog)
    for info in registry:
        catalog_id, injector = catalog[info.type_name]
        assert info.catalog_id == catalog_id
        assert injector.startswith(_INJECTOR_WORD[info.injector])
        assert issubclass(info.params_model, FaultParams)


def test_lookup_and_unknown_type() -> None:
    registry = FaultRegistry(builtin_fault_types())
    assert registry.get("model.kv_bitflip").catalog_id == "F-MDL-02"
    assert "api.latency" in registry
    assert len(registry) == 18
    with pytest.raises(UnknownFaultTypeError, match="known types") as info:
        registry.get("model.kv_bitflp")
    assert info.value.type_name == "model.kv_bitflp"


def test_for_injector() -> None:
    registry = FaultRegistry(builtin_fault_types())
    names = [i.type_name for i in registry.for_injector(Injector.PROXY)]
    assert names == ["api.error", "api.latency", "api.request_mutation", "api.stream_cut"]


def test_duplicate_registration_is_refused() -> None:
    info = builtin_fault_types()[0]
    registry = FaultRegistry([info])
    with pytest.raises(FaultError, match="already registered"):
        registry.register(info)


def test_validate_params_uses_the_model() -> None:
    registry = FaultRegistry(builtin_fault_types())
    params = registry.validate_params("api.latency", {"delay": "800ms", "excludeCanary": True})
    assert params.model_dump(by_alias=True, mode="json")["delay"] == "800ms"
    with pytest.raises(ValidationError):
        registry.validate_params("api.latency", {"delay": "800ms", "dely": "1s"})


def test_default_registry_is_cached_and_complete() -> None:
    assert default_registry() is default_registry()
    assert set(default_registry().names()) >= {i.type_name for i in builtin_fault_types()}


def test_info_rejects_bad_metadata() -> None:
    with pytest.raises(ValueError, match=r"layer\.snake_name"):
        FaultTypeInfo("Bad", "F-X-01", FaultParams, Injector.PROXY, "x")
    with pytest.raises(ValueError, match="module:Class"):
        FaultTypeInfo("x.y", "F-X-01", FaultParams, Injector.PROXY, "x", executor="nope")
    with pytest.raises(TypeError, match="FaultParams"):
        FaultTypeInfo("x.y", "F-X-01", dict, Injector.PROXY, "x")  # type: ignore[arg-type]


# --- executors and plugins -------------------------------------------------------------------

PLUGIN_SOURCE = textwrap.dedent(
    """
    from llm_chaos.faults.base import Fault, FaultHandle, FaultParams, FaultTypeInfo, Injector

    class EchoParams(FaultParams):
        message: str = "hi"

    INFO = FaultTypeInfo(
        type_name="demo.echo",
        catalog_id="F-DEMO-01",
        params_model=EchoParams,
        injector=Injector.PROXY,
        summary="A plugin fault used by the registry tests.",
        executor="llmchaos_demo_plugin:EchoFault",
    )

    class EchoFault(Fault[EchoParams]):
        info = INFO

        def inject(self, handle: FaultHandle) -> None:
            handle.details["message"] = self.params.message

        def recover(self, handle: FaultHandle) -> None:
            handle.recovered = True

    class NotAFault:
        pass

    TWO = [
        FaultTypeInfo("demo.one", "F-DEMO-02", EchoParams, Injector.NODE, "one"),
        FaultTypeInfo("demo.two", "F-DEMO-03", EchoParams, Injector.NODE, "two"),
    ]
    CLASH = [
        FaultTypeInfo("demo.three", "F-DEMO-04", EchoParams, Injector.NODE, "three"),
        FaultTypeInfo("api.latency", "F-DEMO-05", EchoParams, Injector.NODE, "clash"),
    ]
    BAD = 42
    """
)


@pytest.fixture
def plugin_module(tmp_path: Path) -> Iterator[str]:
    """A dummy third-party package, importable for the duration of one test."""
    (tmp_path / "llmchaos_demo_plugin.py").write_text(PLUGIN_SOURCE, encoding="utf-8")
    sys.path.insert(0, str(tmp_path))
    try:
        yield "llmchaos_demo_plugin"
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("llmchaos_demo_plugin", None)


def _ep(name: str, value: str) -> EntryPoint:
    return EntryPoint(name=name, value=value, group=ENTRY_POINT_GROUP)


def test_discover_registers_plugins_and_skips_broken_ones(
    plugin_module: str, caplog: pytest.LogCaptureFixture
) -> None:
    registry = FaultRegistry(builtin_fault_types())
    eps = [
        _ep("echo", f"{plugin_module}:INFO"),
        _ep("two", f"{plugin_module}:TWO"),
        _ep("clash", f"{plugin_module}:CLASH"),
        _ep("bad", f"{plugin_module}:BAD"),
        _ep("missing", "llmchaos_no_such_module:INFO"),
    ]
    added = registry.discover(lambda: eps)
    assert added == ["demo.echo", "demo.one", "demo.two"]
    assert "demo.three" not in registry  # a clashing plugin is not half-registered
    assert registry.get("api.latency").catalog_id == "F-API-01"  # built-in not replaced
    skipped = [r for r in caplog.records if r.getMessage() == "skipping fault plugin"]
    assert len(skipped) == 3


def test_discover_reads_installed_entry_points() -> None:
    # Nothing is installed under the group in the dev environment; the call must still work.
    assert FaultRegistry().discover() == []


def test_load_executor_imports_lazily_and_checks_the_class(plugin_module: str) -> None:
    registry = FaultRegistry()
    registry.discover(lambda: [_ep("echo", f"{plugin_module}:INFO")])
    executor = registry.load_executor("demo.echo")
    assert executor.__name__ == "EchoFault"
    assert executor.info.type_name == "demo.echo"


def test_load_executor_errors(plugin_module: str) -> None:
    registry = FaultRegistry(builtin_fault_types())
    with pytest.raises(FaultError, match="no executor yet"):
        registry.load_executor("model.kv_bitflip")
    params = builtin_fault_types()[0].params_model
    for executor, match in [
        ("llmchaos_no_such_module:X", "cannot load"),
        (f"{plugin_module}:Missing", "cannot load"),
        (f"{plugin_module}:NotAFault", "not a Fault subclass"),
        (f"{plugin_module}:EchoFault", "does not declare info"),
    ]:
        name = f"demo.case{len(registry)}"
        registry.register(
            FaultTypeInfo(name, "F-X-01", params, Injector.PROXY, "x", executor=executor)
        )
        with pytest.raises(FaultError, match=match):
            registry.load_executor(name)
