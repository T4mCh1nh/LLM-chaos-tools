"""Where an FCP server runs executor calls (``validate``, ``inject``, ``recover``).

Executors are synchronous and may block (a ``tc`` call, a GPU copy), so the server never calls
them on the event loop. The default runs them in a worker thread. The engine plugin (LC-030)
supplies its own dispatcher that queues each call and runs it on the worker thread at the next
safe point between forward steps (docs/03, "Engine plugin design").
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Protocol, TypeVar

__all__ = ["Dispatcher", "InlineDispatcher", "ThreadDispatcher"]

T = TypeVar("T")


class Dispatcher(Protocol):
    """Runs one executor call and returns its result, or raises its exception."""

    async def run(self, fn: Callable[[], T]) -> T:
        """Run ``fn`` where executor code is allowed to run."""
        ...


class ThreadDispatcher:
    """Run each call in the default thread pool (``asyncio.to_thread``)."""

    async def run(self, fn: Callable[[], T]) -> T:
        """Run ``fn`` in a worker thread."""
        return await asyncio.to_thread(fn)


class InlineDispatcher:
    """Run each call directly on the event loop. Only for executors that never block (tests)."""

    async def run(self, fn: Callable[[], T]) -> T:
        """Run ``fn`` now."""
        return fn()
