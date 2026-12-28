"""Run coroutines from sync Daffi worker threads.

Korvo uses sync Daffi for transport, but service methods and membership hooks
may be ``async def``. A dedicated background event loop bridges the two.
"""

from __future__ import annotations

import asyncio
import atexit
import inspect
import threading
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

T = TypeVar("T")


class AsyncBridge:
    """Process-wide background asyncio loop for bridging sync → async."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()

    def ensure_started(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._thread is not None and self._thread.is_alive():
                return self._loop
            self._ready.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="korvo-async-bridge",
                daemon=True,
            )
            self._thread.start()
            if not self._ready.wait(timeout=5.0):
                raise RuntimeError("Korvo async bridge failed to start")
            assert self._loop is not None
            return self._loop

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        loop.run_forever()
        loop.close()

    def run(self, awaitable: Awaitable[T], *, timeout: float | None = None) -> T:
        """Block until *awaitable* completes on the bridge loop."""
        loop = self.ensure_started()
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            raise RuntimeError(
                "Cannot bridge a coroutine onto the Korvo async loop from itself"
            )
        future = asyncio.run_coroutine_threadsafe(awaitable, loop)
        return future.result(timeout=timeout)

    def stop(self) -> None:
        with self._lock:
            loop = self._loop
            thread = self._thread
            self._loop = None
            self._thread = None
        if loop is not None:
            loop.call_soon_threadsafe(loop.stop)
        if thread is not None:
            thread.join(timeout=2.0)


BRIDGE = AsyncBridge()
atexit.register(BRIDGE.stop)


def invoke_maybe_async(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Call *func*; if it returns/is a coroutine, run it on the bridge loop."""
    if inspect.iscoroutinefunction(func):
        return BRIDGE.run(func(*args, **kwargs))
    result = func(*args, **kwargs)
    if inspect.isawaitable(result):
        return BRIDGE.run(result)
    return result
