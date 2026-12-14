"""The fault registry: type name -> metadata, params model and (lazily) executor class.

The registry is pure: it holds :class:`FaultTypeInfo` records and imports an executor only when
an injector asks for it with :meth:`FaultRegistry.load_executor`. The control plane (spec
validation, ``llmchaos faults list``) never triggers that import, so it never loads torch.

Third-party packages add fault types through the ``llm_chaos.faults`` entry-point group. Each
entry point names a :class:`FaultTypeInfo` or an iterable of them.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import cache
from importlib.metadata import EntryPoint, entry_points

from llm_chaos.errors import FaultError, UnknownFaultTypeError
from llm_chaos.faults.api import params as api_params
from llm_chaos.faults.base import Fault, FaultParams, FaultTypeInfo, Injector
from llm_chaos.faults.comm import params as comm_params
from llm_chaos.faults.gpu import params as gpu_params
from llm_chaos.faults.infra import params as infra_params
from llm_chaos.faults.model import params as model_params

# FaultParams, FaultTypeInfo and Injector are re-exported: the spec package may import only
# this module and the params modules (docs/03, "Layering rules").
__all__ = [
    "ENTRY_POINT_GROUP",
    "FaultParams",
    "FaultRegistry",
    "FaultTypeInfo",
    "Injector",
    "builtin_fault_types",
    "default_registry",
]

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "llm_chaos.faults"

EntryPointSource = Callable[[], Iterable[EntryPoint]]


def builtin_fault_types() -> tuple[FaultTypeInfo, ...]:
    """Return every fault type of docs/04-fault-catalog.md, in catalog order."""
    return (
        *api_params.FAULT_TYPES,
        *infra_params.FAULT_TYPES,
        *gpu_params.FAULT_TYPES,
        *model_params.FAULT_TYPES,
        *comm_params.FAULT_TYPES,
    )


def _group_entry_points(group: str) -> EntryPointSource:
    return lambda: entry_points(group=group)


class FaultRegistry:
    """A set of fault types, keyed by type name.

    Args:
        infos: The fault types to start with.
    """

    def __init__(self, infos: Iterable[FaultTypeInfo] = ()) -> None:
        self._infos: dict[str, FaultTypeInfo] = {}
        for info in infos:
            self.register(info)

    def register(self, info: FaultTypeInfo) -> None:
        """Add a fault type.

        Raises:
            FaultError: If a type of the same name is already registered. A plugin cannot
                replace a built-in type.
        """
        if info.type_name in self._infos:
            raise FaultError(f"fault type {info.type_name!r} is already registered")
        self._infos[info.type_name] = info

    def get(self, type_name: str) -> FaultTypeInfo:
        """Return the metadata of a fault type.

        Raises:
            UnknownFaultTypeError: If no such type is registered.
        """
        try:
            return self._infos[type_name]
        except KeyError:
            known = ", ".join(sorted(self._infos))
            raise UnknownFaultTypeError(
                type_name, f"unknown fault type {type_name!r}; known types: {known}"
            ) from None

    def __contains__(self, type_name: object) -> bool:
        return type_name in self._infos

    def __iter__(self) -> Iterator[FaultTypeInfo]:
        return iter(self._infos.values())

    def __len__(self) -> int:
        return len(self._infos)

    def names(self) -> list[str]:
        """Return the registered type names, sorted."""
        return sorted(self._infos)

    def for_injector(self, injector: Injector) -> list[FaultTypeInfo]:
        """Return the types an injector kind executes, sorted by name."""
        return sorted(
            (i for i in self._infos.values() if i.injector is injector),
            key=lambda i: i.type_name,
        )

    def validate_params(self, type_name: str, data: Mapping[str, object]) -> FaultParams:
        """Validate raw params against the type's params model.

        Raises:
            UnknownFaultTypeError: If no such type is registered.
            pydantic.ValidationError: If the params are invalid; its errors carry field paths.
        """
        return self.get(type_name).params_model.model_validate(data)

    def load_executor(self, type_name: str) -> type[Fault[FaultParams]]:
        """Import and return the executor class of a fault type. Only injectors call this.

        Raises:
            UnknownFaultTypeError: If no such type is registered.
            FaultError: If the type has no executor yet, the import fails, or the class does
                not match its metadata.
        """
        info = self.get(type_name)
        if info.executor is None:
            card = f" (card {info.card})" if info.card else ""
            raise FaultError(f"fault type {type_name!r} has no executor yet{card}")
        module_name, _, attr = info.executor.partition(":")
        try:
            obj = getattr(importlib.import_module(module_name), attr)
        except (ImportError, AttributeError) as exc:
            raise FaultError(f"cannot load executor {info.executor!r}: {exc}") from exc
        if not (isinstance(obj, type) and issubclass(obj, Fault)):
            raise FaultError(f"executor {info.executor!r} is not a Fault subclass")
        if getattr(obj, "info", None) is not info:
            raise FaultError(f"executor {info.executor!r} does not declare info for {type_name!r}")
        executor: type[Fault[FaultParams]] = obj
        return executor

    def discover(self, source: EntryPointSource | None = None) -> list[str]:
        """Register the fault types published under the ``llm_chaos.faults`` entry points.

        A broken plugin is logged and skipped: it must not stop the built-in faults (and so
        recovery and panic) from working.

        Args:
            source: Returns the entry points to load. Defaults to the installed packages.

        Returns:
            The type names that were added.
        """
        load = _group_entry_points(ENTRY_POINT_GROUP) if source is None else source
        added: list[str] = []
        for ep in load():
            try:
                infos = _infos_of(ep.load(), ep.name)
                names = [info.type_name for info in infos]
                clashes = sorted(n for n in set(names) if n in self._infos or names.count(n) > 1)
                if clashes:  # all or nothing: never half-register a plugin
                    raise FaultError(f"fault types already registered: {', '.join(clashes)}")
                for info in infos:
                    self.register(info)
                added.extend(names)
            except Exception:
                logger.exception(
                    "skipping fault plugin", extra={"entry_point": ep.name, "value": ep.value}
                )
        return added


def _infos_of(obj: object, name: str) -> list[FaultTypeInfo]:
    if isinstance(obj, FaultTypeInfo):
        return [obj]
    if isinstance(obj, Iterable) and not isinstance(obj, str | bytes):
        items = list(obj)
        if items and all(isinstance(i, FaultTypeInfo) for i in items):
            return items
    raise FaultError(f"entry point {name!r} must name a FaultTypeInfo or a list of them")


@cache
def default_registry() -> FaultRegistry:
    """Return the process-wide registry: the built-in types plus installed plugins."""
    registry = FaultRegistry(builtin_fault_types())
    registry.discover()
    return registry
