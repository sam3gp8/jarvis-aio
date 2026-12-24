"""M13 — bridge JARVIS's streamed answer tokens into Home Assistant's chat log.

HA 2025.7+ exposes ``ChatLog.async_add_delta_content_stream(agent_id, stream)``:
given an async generator of assistant-content deltas, HA's voice pipeline can
begin TTS on the first sentence while the rest of the answer is still generating.
JARVIS's agent produces its answer by streaming text chunks through a sync
``on_text_delta`` callback (see ``agent.run_agent`` / ``tool_driver``). This module
bridges the two: the callback feeds a queue, an async generator drains it, and the
agent runs concurrently.

Everything here is fail-closed and additive. It engages only when the owner has
turned on the ``streaming_reply`` capability (default off, a Governance switch),
the chosen provider can stream, and the running HA actually exposes the chat-log
delta API. On any error the caller falls back to the unchanged whole-answer path,
so a provider that cannot stream — or an HA without the API — behaves exactly as
before. A tool call is never streamed as text; only the spoken answer is.
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

# HA's ChatLog streaming entry point (2025.7+). Probed with hasattr so an older
# core, or a stubbed chat log, simply reports "can't stream" and we stay whole-
# answer.
_STREAM_METHOD = "async_add_delta_content_stream"


def chat_log_can_stream(chat_log: Any) -> bool:
    """True when this HA chat log exposes the delta-stream API."""
    return chat_log is not None and hasattr(chat_log, _STREAM_METHOD)


def streaming_reply_enabled(config: Optional[dict]) -> bool:
    """The owner-facing opt-in. Ships off: streaming changes which speaker and
    pipeline produce the reply, so it is a capability the owner turns on."""
    if not config:
        return False
    return bool(config.get("streaming_reply"))


def wants_streaming(config: Optional[dict], chat_log: Any) -> bool:
    """Whether to attempt streaming this turn. Provider capability is checked
    later by the agent (it calls ``on_text_delta`` only when its client streams);
    the bridge's ``spoke`` flag reports whether anything actually streamed."""
    return streaming_reply_enabled(config) and chat_log_can_stream(chat_log)


class ReplyStreamBridge:
    """Bridges a sync ``on_text_delta`` callback to the async delta generator
    HA's chat log consumes. The agent runs as a concurrent task and pushes text
    chunks through :meth:`on_delta`; :meth:`feed` hands HA a generator that drains
    them. The generator emits the ``{"role": "assistant"}`` marker only with the
    first real chunk, so a turn that never streams (a non-streaming provider)
    produces an empty stream HA can ignore, and the caller then speaks the whole
    answer as usual."""

    _DONE = object()

    def __init__(self) -> None:
        self._queue: asyncio.Queue = asyncio.Queue()
        self.spoke = False      # did any text delta actually reach HA?
        self.received = False   # did the agent stream anything at all?
        self._role_sent = False

    # ── producer side (called from the agent, same event loop, never blocks) ──
    def on_delta(self, chunk: str) -> None:
        if chunk:
            self.received = True
            self._queue.put_nowait(chunk)

    def finish(self) -> None:
        """Signal end-of-answer. Safe to call exactly once, in a finally."""
        self._queue.put_nowait(self._DONE)

    # ── consumer side (handed to HA) ──────────────────────────────────────────
    async def _stream(self):
        while True:
            item = await self._queue.get()
            if item is self._DONE:
                return
            if not self._role_sent:
                self._role_sent = True
                self.spoke = True
                yield {"role": "assistant"}
            yield {"content": item}

    async def feed(self, chat_log: Any, agent_id: str) -> None:
        """Drive HA's chat-log delta consumer with this turn's token stream.
        Returns when the agent has signalled done (the generator ends). Raises if
        HA's API rejects the stream — the caller catches and falls back."""
        method = getattr(chat_log, _STREAM_METHOD)
        res = method(agent_id, self._stream())
        if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
            await res
        elif hasattr(res, "__aiter__"):
            # Some HA versions return an async iterator of the resulting content;
            # drain it so the stream is fully consumed.
            async for _ in res:
                pass


async def run_streamed(run_agent_coro_factory, bridge: "ReplyStreamBridge",
                       chat_log: Any, agent_id: str) -> Any:
    """Run the agent concurrently with feeding HA, and return the agent's result.

    ``run_agent_coro_factory`` is a zero-arg callable returning the ``run_agent``
    coroutine (already bound with ``on_text_delta=bridge.on_delta``). The agent
    runs as a task; its context (contextvars — requester, correlation scope,
    language) is copied into the task by ``create_task``, so turn-scoped state
    carries over. The bridge is finished in a finally, so the HA generator always
    terminates even if the agent raises. Feed errors are swallowed here — the
    agent result still returns, and the caller decides whether anything streamed
    (``bridge.spoke``) before suppressing the whole-answer speak."""
    agent_task = asyncio.ensure_future(run_agent_coro_factory())

    async def _runner():
        try:
            return await agent_task
        finally:
            bridge.finish()

    runner_task = asyncio.ensure_future(_runner())
    try:
        await bridge.feed(chat_log, agent_id)
    except Exception:
        # HA rejected the stream; let the agent finish and report nothing spoke.
        bridge.spoke = False
    return await runner_task
