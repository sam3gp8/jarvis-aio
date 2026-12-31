"""Shared runtime for optional, full-capability delegated agent backends.

A delegated backend hands a task to an external provider agent SDK (Google
Antigravity, the Anthropic Claude Agent SDK, the OpenAI Agents SDK, ...). Each
such SDK runs its own agentic tool loop with full host capability, so every
delegated backend is opt-in, off by default, and gated behind an explicit
user-facing warning in Settings. None of the provider SDKs is a runtime
dependency: each is imported lazily only when its backend is enabled, so the
integration always loads and runs fully offline/local-first when they are
disabled.

This module holds the pieces every backend shares:

* the sanitized error hierarchy,
* workspace validation (exactly one existing directory),
* the private-event-loop worker-thread runner that keeps a provider SDK's
  synchronous imports and local-harness/subprocess startup off Home Assistant's
  event loop while still enforcing a hard time budget.
"""
from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path
from typing import Any, Awaitable, Callable


class DelegatedBackendError(RuntimeError):
    """Base error for sanitized delegated-backend failures."""


class DelegatedUnavailableError(DelegatedBackendError):
    """Raised when the optional provider SDK is not installed."""


class DelegatedTimeoutError(DelegatedBackendError):
    """Raised when a delegated task exceeds its configured time budget."""


def resolve_single_workspace(workspace: str) -> str:
    """Resolve and validate a single existing workspace directory.

    Returns the canonical path string. Raises ValueError if the workspace is
    blank, does not exist, or is not a directory. Symlinks are resolved so the
    stored path is canonical; the workspace is working context for the delegated
    agent, not a security boundary.
    """
    raw = str(workspace or "").strip()
    if not raw:
        raise ValueError("Exactly one explicit workspace directory is required.")
    path = Path(os.path.expandvars(raw)).expanduser()
    try:
        canonical = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError("The workspace must be an existing directory.") from None
    if not canonical.is_dir():
        raise ValueError("The workspace must be an existing directory.")
    return str(canonical)


async def run_on_private_loop(
    make_coro: Callable[[], Awaitable[Any]],
    *,
    timeout_s: float,
    thread_name: str = "jarvis-delegated",
    drain_s: float = 10.0,
    join_s: float = 10.0,
) -> Any:
    """Run ``make_coro()`` to completion on a private event loop in a worker thread.

    Provider agent SDKs perform synchronous imports and local-harness/subprocess
    startup during session entry. Running the whole session on a dedicated loop
    prevents those operations from blocking Home Assistant's event loop and keeps
    SDK resources on the loop that owns them.

    ``make_coro`` is a zero-argument callable invoked ON the private loop, so the
    coroutine (and anything it awaits) is created by the loop that will run it.
    Raises ``asyncio.TimeoutError`` if the coroutine exceeds ``timeout_s``.
    """
    ready = threading.Event()
    work_done = threading.Event()
    worker: dict[str, Any] = {}

    def run_loop() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        worker["loop"] = loop
        loop.call_soon(ready.set)
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    thread = threading.Thread(target=run_loop, name=thread_name, daemon=True)
    thread.start()
    await asyncio.to_thread(ready.wait)
    loop = worker["loop"]

    async def run_work() -> Any:
        try:
            return await make_coro()
        finally:
            # Signal only after the provider session has had a chance to release
            # its resources. The caller stops the loop after this signal so
            # run_coroutine_threadsafe can deliver the completed result before the
            # worker exits.
            work_done.set()

    work_future = asyncio.run_coroutine_threadsafe(run_work(), loop)
    try:
        return await asyncio.wait_for(
            asyncio.wrap_future(work_future), timeout=timeout_s
        )
    except (asyncio.TimeoutError, asyncio.CancelledError):
        work_future.cancel()
        raise
    finally:
        if not work_done.is_set():
            await asyncio.to_thread(work_done.wait, drain_s)
        loop.call_soon_threadsafe(loop.stop)
        await asyncio.to_thread(thread.join, join_s)
