"""One asyncio loop on its own thread for chat turns and the model client (from CodeAnalyzer).

Model clients are bound to the loop that used them, so the desktop keeps one loop running."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import Callable, Coroutine
from typing import Any


class CommandLoop:
    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._current: concurrent.futures.Future[Any] | None = None
        self._thread = threading.Thread(target=self._run_forever, name="frameharness-loop", daemon=True)
        self._thread.start()

    def _run_forever(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def run(self, coroutine: Coroutine[Any, Any, Any]) -> Any:
        """Run one coroutine on the loop and wait for it (the calling thread blocks). ``cancel_current`` can stop it;
        it then raises ``asyncio.CancelledError``."""
        future = self.submit(coroutine)
        self._current = future
        try:
            return future.result()
        except concurrent.futures.CancelledError as exc:
            raise asyncio.CancelledError() from exc
        finally:
            self._current = None

    def submit(self, coroutine: Coroutine[Any, Any, Any]) -> concurrent.futures.Future[Any]:
        """Start a coroutine on the loop without waiting; safe from any thread."""
        if self._loop.is_closed():
            coroutine.close()
            raise RuntimeError("The command event loop is closed.")
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop)

    def cancel_current(self) -> None:
        """Cancel the coroutine a thread is waiting for in ``run`` (the chat's Stop button)."""
        future = self._current
        if future is not None:
            future.cancel()

    def call_soon_threadsafe(self, callback: Callable[..., Any], *args: Any) -> None:
        """Schedule a callback on the loop from a UI or worker thread."""
        if self._loop.is_closed():
            raise RuntimeError("The command event loop is closed.")
        self._loop.call_soon_threadsafe(callback, *args)

    def close(self) -> None:
        """Cancel what still runs, stop the loop and join its thread."""
        if self._loop.is_closed():
            return

        async def drain() -> None:
            others = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
            for task in others:
                task.cancel()
            await asyncio.gather(*others, return_exceptions=True)
            await self._loop.shutdown_asyncgens()
            await self._loop.shutdown_default_executor()

        try:
            asyncio.run_coroutine_threadsafe(drain(), self._loop).result(timeout=30)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=10)
            if not self._thread.is_alive():
                self._loop.close()
