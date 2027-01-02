"""
JARVIS — LLM provider abstraction.

The agent doesn't know or care which LLM backend it's talking to. This
module gives every backend the same interface so swapping providers is a
configuration change rather than a code rewrite.

Supported backends today:
  - groq        (default — fast, free tier, OpenAI-compatible API)
  - openai      (OpenAI direct, or any OpenAI-compatible endpoint)
  - ollama      (local, self-hosted via OpenAI-compatible endpoint)
  - gemini      (Google GenAI SDK via the native Interactions API)
  - anthropic   (Claude API)
  - custom      (any OpenAI-compatible endpoint with a base_url)

Adding a new backend: subclass LLMProvider and register it in PROVIDERS.
Everything else — conversation, camera, briefings, sentinel — uses the
uniform interface and doesn't need changes.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import re
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from typing import Any, Optional

_LOGGER = logging.getLogger(__name__)

# Per-request correlation id (MCU Tranche 1 — token cost accounting). Every LLM
# call made in service of ONE request/cognitive cycle (a conversation turn, an
# observer event) shares an id, so telemetry can answer "what did that one thing
# cost across the classifier / reasoning / vision / conversation tiers it
# touched". It is a contextvar so it flows across `await` within the request's
# asyncio task — and is copied into any task spawned mid-request — without
# threading an argument through every provider call site. Observe-only: the id
# is pure telemetry metadata and never changes a response or a decision.
_CORRELATION_ID: "contextvars.ContextVar[str]" = contextvars.ContextVar(
    "jarvis_llm_correlation_id", default="")


def current_correlation_id() -> str:
    """The correlation id in effect for the current request, or ``""``."""
    try:
        return _CORRELATION_ID.get() or ""
    except Exception:  # pragma: no cover - defensive; a bare contextvar get can't fail
        return ""


@contextlib.contextmanager
def correlation_scope(correlation_id: str):
    """Tag every ``UsageRecord`` emitted inside this scope with ``correlation_id``.

    Wrap a request boundary (a conversation turn, a cognitive cycle) with this so
    all the LLM calls it drives share one id. Nested scopes restore the outer id
    on exit, and an empty/blank id is a harmless no-op tag. Observe-only and
    never raises into the wrapped body — a contextvar set/reset cannot fail, but
    the reset is still guarded so a telemetry concern can never break a request.
    """
    token = None
    try:
        token = _CORRELATION_ID.set(str(correlation_id or ""))
        yield
    finally:
        if token is not None:
            try:
                _CORRELATION_ID.reset(token)
            except Exception:  # pragma: no cover - defensive
                pass

# Phase TC2 (shadow): emit a kernel token-telemetry UsageRecord per provider
# call, observe-only. A module constant gates it; off disables it entirely.
# Shadow only — it never changes a response or raises into a call.
TOKEN_TELEMETRY_SHADOW = True

# Phase TC4 (enforce): the status panel reads the real measured usage below
# instead of a placeholder guess. There is no independent legacy estimate to run
# a TC3 agreement-parity against (the panel showed a literal "—"), and the record
# *is* the ground truth for a pure measurement primitive, so this advances
# shadow → enforce directly. Additive and fail-safe: the panel reverts to "—" if
# this is off or anything faults. Owner-authorized ON by default; kill-switch
# back to the placeholder: TOKEN_TELEMETRY_ENFORCE / the `token_telemetry_enforce`
# config key.
TOKEN_TELEMETRY_ENFORCE = True

# Session-scoped ring of measured UsageRecords (cleared on restart, like the
# panel's uptime / announcements-today figures). Bounded so a long-running home
# can't grow it without limit; the panel summarizes a snapshot of it.
_USAGE_RECORDS: "deque" = deque(maxlen=2000)

# Durable (cross-restart) telemetry (MCU Tranche 1 — token cost accounting).
# The ring above is session-scoped and feeds the live panel. This second buffer
# holds records NOT YET folded into the on-disk per-day / lifetime roll-ups; the
# persistence flush (a scheduler tick + on unload) drains it, so each record is
# persisted exactly once and the durable spend survives a restart. Bounded so a
# flush that never runs can't grow it without limit. Kill-switch:
# TOKEN_TELEMETRY_PERSIST / the `token_telemetry_persist` config key.
TOKEN_TELEMETRY_PERSIST = True
_PENDING_PERSIST: "deque" = deque(maxlen=20000)
_PRICES = None  # lazily built default_price_book(), reused across calls


def _price_book():
    """The default (operator-overridable) price book, built once and reused."""
    global _PRICES
    if _PRICES is None:
        from .kernel import token_telemetry as _tt
        _PRICES = _tt.default_price_book()
    return _PRICES


def usage_records() -> tuple:
    """Snapshot of the measured per-call usage records (newest last).

    A tuple copy so a reader (the status panel) never trips over concurrent
    appends from a provider call.
    """
    return tuple(_USAGE_RECORDS)


def telemetry_enforce_enabled() -> bool:
    """Whether the panel may read measured telemetry (TC4 enforce, kill-switched)."""
    if not TOKEN_TELEMETRY_ENFORCE:
        return False
    try:
        from . import jarvis_config
        if jarvis_config.get("token_telemetry_enforce", True) is False:
            return False
    except Exception:  # noqa: BLE001
        pass
    return True


def telemetry_persist_enabled() -> bool:
    """Whether drained records are written to the durable store (kill-switched).

    Checked at flush time (not on the hot call path): if off, the flush still
    drains the pending buffer and discards it, so the buffer stays bounded and no
    file is written."""
    if not TOKEN_TELEMETRY_PERSIST:
        return False
    try:
        from . import jarvis_config
        if jarvis_config.get("token_telemetry_persist", True) is False:
            return False
    except Exception:  # noqa: BLE001
        pass
    return True


def drain_pending_records() -> tuple:
    """Return the records awaiting persistence and clear the buffer, so each is
    folded into the durable store exactly once. A tuple copy, so a reader never
    trips over a concurrent append from a provider call."""
    out = tuple(_PENDING_PERSIST)
    _PENDING_PERSIST.clear()
    return out


def telemetry_est_cost() -> str:
    """Formatted session LLM spend estimate for the status panel, or "—".

    TC4 enforce: sums the retained, priced :class:`UsageRecord`s through the
    kernel's pure ``summarize`` and formats the total. Fail-safe — the enforce
    kill-switch being off, any fault, no calls yet, or an unpriced-only total
    (cost ``0``) all yield the "—" placeholder the panel showed before, so the
    figure never regresses the panel or implies a misleading free "$0.0000".
    Cost is an estimate from an operator-overridable price book; a trailing "+"
    marks the total as a conservative lower bound when any call used a model the
    price book doesn't know (so it contributed $0 and real spend is higher).
    """
    try:
        if not telemetry_enforce_enabled():
            return "—"
        records = usage_records()
        if not records:
            return "—"
        from .kernel import token_telemetry as _tt

        totals = _tt.summarize(records)
        if totals.calls <= 0 or totals.estimated_cost_usd <= 0:
            return "—"
        # "+" marks the figure as a conservative LOWER BOUND: at least one call
        # used a model absent from the price book, so it contributed $0 and the
        # real spend is higher. Flagging it keeps the panel honest instead of
        # silently under-counting an unpriced model as free.
        book = _price_book()
        unpriced = any(
            r.total_tokens > 0 and book.price_for(getattr(r, "model", "") or "") is None
            for r in records)
        return f"${totals.estimated_cost_usd:.4f}" + ("+" if unpriced else "")
    except Exception:  # noqa: BLE001 - observe-only panel figure, never fatal
        return "—"


def telemetry_breakdown() -> dict:
    """Session token-usage breakdown for diagnostics: overall totals plus a
    per-tier, per-model and per-request (correlation) split of the measured
    ``UsageRecord``s (TC4). The tier split answers "how many tokens does each
    cognitive tier consume"; the correlation split answers "what did one request
    cost across all the tiers it touched" — ``correlations`` counts the distinct
    correlated requests and ``top_correlations`` lists the costliest few
    (Tranche 1 — token cost accounting).

    Fail-safe and JSON-safe: returns a plain dict of plain numbers, or ``{}`` when
    the enforce kill-switch is off, there are no records, or anything faults.
    Costs are estimates from the operator-overridable price book (an unpriced
    model contributes $0), and the ring is session-scoped (cleared on restart),
    so the figures are a lower-bound snapshot, not a billing record. Never raises.
    """
    try:
        if not telemetry_enforce_enabled():
            return {}
        records = usage_records()
        if not records:
            return {}
        from .kernel import token_telemetry as _tt

        def _tot(t) -> dict:
            return {
                "calls": t.calls,
                "input_tokens": t.input_tokens,
                "output_tokens": t.output_tokens,
                "cached_tokens": t.cached_tokens,
                "estimated_cost_usd": round(t.estimated_cost_usd, 6),
            }

        # by_correlation can hold one bucket per request, so surface only the
        # costliest few (and never the empty-id bucket) to keep the diagnostics
        # dump bounded. The full grouping stays available via the pure primitive.
        corr = _tt.by_correlation(records)
        top_corr = sorted(
            ((k, v) for k, v in corr.items() if k),
            key=lambda kv: (kv[1].estimated_cost_usd, kv[1].total_tokens),
            reverse=True,
        )[:10]

        return {
            "records": len(records),
            "total": _tot(_tt.summarize(records)),
            "by_tier": {k: _tot(v) for k, v in _tt.by_tier(records).items()},
            "by_model": {k: _tot(v) for k, v in _tt.by_model(records).items()},
            "correlations": sum(1 for k in corr if k),
            "top_correlations": {k: _tot(v) for k, v in top_corr},
        }
    except Exception:  # noqa: BLE001 - diagnostics read, never fatal
        return {}


def _record_usage_shadow(resp: Any, provider_name: str, model: str,
                         tier: str = "") -> None:
    """Record a kernel ``token_telemetry.UsageRecord`` from a provider response.

    Reads the actual input / output / cached token counts off the provider's
    usage object — defensively across OpenAI/Groq (``prompt_tokens`` /
    ``completion_tokens`` / ``prompt_tokens_details.cached_tokens``), Anthropic
    (``input_tokens`` / ``output_tokens`` / ``cache_read_input_tokens``) and
    Gemini (``usage_metadata.*_token_count``) shapes — prices them against the
    default price book, and retains the record in the bounded session ring that
    the status panel summarizes (TC4). Still observe-only on the call path: it
    never changes a response. Kill-switched via :data:`TOKEN_TELEMETRY_SHADOW`;
    never raises into the caller.

    ``tier`` attributes the call to a cognitive tier (classifier / reasoning /
    review / conversation / vision) so ``by_tier`` is meaningful; the caller
    passes its provider's ``.tier``. An empty/unknown tier is normalized to
    ``unknown`` by ``record_usage`` (MCU Tranche 1 — token tier accounting).
    """
    if not TOKEN_TELEMETRY_SHADOW:
        return
    try:
        from .kernel import token_telemetry as _tt

        u = getattr(resp, "usage", None) or getattr(resp, "usage_metadata", None)
        if u is None:
            return

        def _g(obj, *names):
            for n in names:
                v = getattr(obj, n, None)
                if v is not None:
                    try:
                        return int(v)
                    except (TypeError, ValueError):
                        continue
            return 0

        inp = _g(u, "prompt_tokens", "input_tokens", "prompt_token_count")
        out = _g(u, "completion_tokens", "output_tokens", "candidates_token_count")
        cached = 0
        details = getattr(u, "prompt_tokens_details", None)
        if details is not None:
            cached = _g(details, "cached_tokens")
        if not cached:
            cached = _g(u, "cache_read_input_tokens", "cached_content_token_count")
        # cached is a subset of the prompt count on these APIs; subtract so input
        # and cached don't double-count in the cost estimate.
        inp = max(0, inp - cached)

        rec = _tt.record_usage(
            provider=str(provider_name or ""),
            model=str(model or ""),
            tier=str(tier or ""),
            input_tokens=inp,
            output_tokens=out,
            cached_tokens=cached,
            correlation_id=current_correlation_id(),
            prices=_price_book(),
        )
        _USAGE_RECORDS.append(rec)
        # Also queue it for the durable store (drained + folded by the flush).
        # Module-flag check only here to keep the call path cheap; the config
        # kill-switch is honored at flush time.
        if TOKEN_TELEMETRY_PERSIST:
            _PENDING_PERSIST.append(rec)
        _LOGGER.debug("token telemetry: %s", rec.to_dict())
    except Exception:  # pragma: no cover - observe-only, must never disrupt a call
        pass


# ─── Standard response shape ─────────────────────────────────────────────────
#
# Every backend returns this structure:
#   {
#     "text": "...",                      # response text (may be empty if tools called)
#     "tool_calls": [                     # list of requested tool calls (or empty)
#       {"id": "call_xyz", "name": "...", "args": {...}},
#     ],
#     "raw": <provider-specific object>,  # for debugging / feeding back
#   }


# ── per-request HTTP ceilings (issue #378) ──────────────────────────────────
# A slow or hung provider must never block a Home Assistant executor
# (SyncWorker) thread indefinitely — that is the root cause of issue #378, where a
# Gemini vision retry sat in the SDK's time.sleep() long enough to tie up HA's
# executor pool and freeze the instance. Give every provider a generous *single
# request* ceiling (cloud providers answer in seconds; a request past this is a
# hang, not a slow success) plus a bounded retry count so the SDK can't sleep-retry
# for minutes. Ollama overrides the timeout with its own longer local-generation
# value (cold model loads are legitimately slow).
PROVIDER_HTTP_TIMEOUT_S = 60.0
PROVIDER_MAX_RETRIES = 2
GEMINI_HTTP_TIMEOUT_MS = int(PROVIDER_HTTP_TIMEOUT_S * 1000)


def _gemini_http_options(base_url: Optional[str]) -> dict:
    """``http_options`` for the google-genai Client with a hard per-request
    timeout (milliseconds, per the SDK) and a bounded retry count, so a flaky
    Gemini can't sleep-retry for minutes inside an executor thread (issue #378).
    ``base_url`` is preserved when set."""
    opts: dict[str, Any] = {
        # google-genai 3.0 changed the Gemini Developer API default from v1beta to
        # v1 (a documented breaking change). The Interactions API
        # (client.interactions.create) runs under v1beta, so pin it explicitly.
        # v1beta was the default under 2.x, so this is a no-op there and keeps the
        # provider correct across the widened >=2.3.0,<4.0.0 requirement.
        "api_version": "v1beta",
        "timeout": GEMINI_HTTP_TIMEOUT_MS,
        "retry_options": {"attempts": PROVIDER_MAX_RETRIES},
    }
    if base_url:
        opts["base_url"] = base_url
    return opts


# ── LLM call latency instrumentation (MCU latency work) ──────────────────────
# Every completed chat round-trip logs its wall-clock time, so a slow turn's
# cost is attributable to the model call vs. the rest of the pipeline. A local
# cold-load (e.g. Gemma 4 26B into the GPU) shows up here as a multi-second (or
# multi-minute) call — logged at WARNING above the threshold, DEBUG otherwise.
LLM_SLOW_CALL_WARN_S = 8.0


def _log_call_latency(provider: str, model: str, elapsed_s: float,
                      had_tools: bool = False) -> None:
    """One line of timing for a finished LLM round-trip. Best-effort — never
    raises into the call path."""
    try:
        ms = int(elapsed_s * 1000)
        if elapsed_s >= LLM_SLOW_CALL_WARN_S:
            _LOGGER.warning("LLM call latency: %s/%s took %d ms%s", provider, model,
                            ms, " (with tools)" if had_tools else "")
        else:
            _LOGGER.debug("LLM call latency: %s/%s took %d ms", provider, model, ms)
    except Exception:
        pass


# ── time-to-first-audio (M13, conversational reflex) ─────────────────────────
# Streaming lets TTS speak the first sentence while the rest still generates, so
# the figure that matters for perceived latency is time-to-FIRST-token, not the
# whole round-trip. Record it per provider+tier so diagnostics can show whether
# streaming actually lowered it against the whole-answer baseline (M13 DoD).
_FIRST_AUDIO_STATS: dict[str, dict] = {}
_FIRST_AUDIO_LOCK = threading.Lock()


def _log_first_audio_latency(provider: str, model: str, elapsed_s: float,
                             tier: str = "", streamed: bool = True) -> None:
    """Record time-to-first-token for one streamed turn — a proxy for
    time-to-first-audio (TTS begins once the first text arrives). Best-effort;
    never raises into the call path."""
    try:
        ms = float(elapsed_s) * 1000.0
        key = f"{provider}:{tier or 'unknown'}"
        with _FIRST_AUDIO_LOCK:
            s = _FIRST_AUDIO_STATS.setdefault(
                key, {"provider": provider, "tier": tier or "unknown", "count": 0,
                      "total_ms": 0.0, "min_ms": None, "max_ms": None, "streamed": 0})
            s["count"] += 1
            s["total_ms"] += ms
            s["min_ms"] = ms if s["min_ms"] is None else min(s["min_ms"], ms)
            s["max_ms"] = ms if s["max_ms"] is None else max(s["max_ms"], ms)
            if streamed:
                s["streamed"] += 1
        _LOGGER.debug("time-to-first-audio: %s/%s %d ms (tier=%s)", provider, model,
                      int(ms), tier or "unknown")
    except Exception:
        pass


def first_audio_stats() -> list[dict]:
    """Snapshot of time-to-first-audio per provider+tier, for diagnostics: count,
    average/min/max ms, and how many of those turns actually streamed."""
    try:
        with _FIRST_AUDIO_LOCK:
            out = []
            for s in _FIRST_AUDIO_STATS.values():
                n = s["count"] or 1
                out.append({
                    "provider": s["provider"], "tier": s["tier"], "count": s["count"],
                    "avg_ms": round(s["total_ms"] / n, 1),
                    "min_ms": round(s["min_ms"], 1) if s["min_ms"] is not None else None,
                    "max_ms": round(s["max_ms"], 1) if s["max_ms"] is not None else None,
                    "streamed": s["streamed"],
                })
            return sorted(out, key=lambda d: (d["provider"], d["tier"]))
    except Exception:
        return []


def reset_first_audio_stats() -> None:
    """Clear the time-to-first-audio tally (used by tests)."""
    try:
        with _FIRST_AUDIO_LOCK:
            _FIRST_AUDIO_STATS.clear()
    except Exception:
        pass


class LLMProvider(ABC):
    """Abstract base for all LLM backends."""

    name: str = "abstract"
    # Which cognitive tier this provider serves, for token-telemetry attribution
    # (classifier / reasoning / review / conversation / vision). Set by the
    # factories that know the role (create_tier_provider, the main-agent builder);
    # defaults to "unknown" so an untagged provider is honestly unattributed rather
    # than mislabelled (MCU Tranche 1 — token tier accounting).
    tier: str = "unknown"

    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url

    @abstractmethod
    def chat(
        self,
        messages: list[dict],
        tools: Optional[list[dict]] = None,
        max_tokens: int = 512,
        temperature: float = 0.7,
        model_override: Optional[str] = None,
        thinking: Optional[bool] = None,
        run_state: Optional[dict[str, Any]] = None,
    ) -> dict:
        """Run a synchronous chat completion. Returns standardised dict.

        model_override lets a caller request a different model for this single
        call (e.g. a vision-capable model for image analysis) without needing
        to create a new provider instance.

        thinking controls extended/internal reasoning on backends that support
        it (see supports_thinking). False requests the least-thinking setting
        available; None leaves the setting unset so the model default applies.
        Ignored by backends that don't support the toggle.

        run_state lets backends keep provider-specific continuation state for
        one agentic run without storing it on a shared provider instance.
        """
        ...

    def supports_vision(self) -> bool:
        """Whether this backend + model can take image inputs."""
        return False

    def supports_thinking(self) -> bool:
        """Whether this backend's `thinking` chat() kwarg has any effect."""
        return False

    def supports_tools(self) -> Optional[bool]:
        """Whether this backend supports function/tool calling.

        True  — the backend always supports it (every cloud provider).
        False — it never does.
        None  — unknown, decide by probing at runtime (local backends, where it
                depends on the pulled model). The shared tool_driver.supports_tools
                turns a None into a cached one-time probe.
        """
        return True

    def prefers_oneshot_compose(self) -> bool:
        """Whether the automation composer should draft with its ONE-SHOT path
        (JARVIS pre-searches and ranks the devices, then asks for the automation
        in a single reply) rather than the multi-step agentic search→create loop.

        A local model served through Ollama can emit a tool call — so the
        tool-capability probe may say True — but it can't reliably DRIVE the
        agentic loop in a large home: it loops on search without committing, or a
        reasoning model exhausts its budget and returns empty. Those are
        different capabilities. Such backends opt into the one-shot path here;
        cloud backends drive the loop, so this stays False for them."""
        return False

    def supports_streaming(self) -> bool:
        """Whether this backend can stream tokens as they generate, so TTS can
        speak the first sentence before the whole answer exists (M13). A backend
        that returns False still works through chat_stream()'s whole-answer
        fallback — it simply emits the finished answer as one delta."""
        return False

    def chat_stream(self, messages, tools=None, max_tokens=512, temperature=0.7,
                    model_override=None, thinking=None, run_state=None):
        """Stream a chat completion as an iterator of event dicts:

            {"type": "text",  "delta": str}      zero or more visible-text chunks
            {"type": "final", "result": {...}}   terminal; the dict chat() returns

        Tool calls are surfaced ONLY in the final event, never as spoken text, so
        a tool call split across deltas executes once and only after it is whole
        and has cleared authority. The base implementation is the whole-answer
        fallback: it runs chat() and emits the answer as a single text delta, so
        every backend is streamable even without native token streaming."""
        result = self.chat(messages, tools=tools, max_tokens=max_tokens,
                            temperature=temperature, model_override=model_override,
                            thinking=thinking, run_state=run_state)
        text = (result or {}).get("text") or ""
        if text:
            yield {"type": "text", "delta": text}
        yield {"type": "final", "result": result or {"text": "", "tool_calls": []}}


# ─── Groq (default) ──────────────────────────────────────────────────────────

class GroqProvider(LLMProvider):
    name = "groq"

    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None):
        super().__init__(api_key, model, base_url)
        try:
            from groq import Groq
        except ImportError as exc:
            raise RuntimeError(
                "groq package not installed — `pip install groq`"
            ) from exc
        kwargs = {"api_key": api_key,
                  "timeout": PROVIDER_HTTP_TIMEOUT_S,
                  "max_retries": PROVIDER_MAX_RETRIES}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = Groq(**kwargs)

    def chat(self, messages, tools=None, max_tokens=512, temperature=0.7, model_override=None,
              thinking=None, run_state=None):
        kwargs: dict[str, Any] = {
            "model": model_override or self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        import time as _time
        _t0 = _time.perf_counter()
        resp = self._client.chat.completions.create(**kwargs)
        choice = resp.choices[0]
        tool_calls = []
        # Check message.tool_calls directly — Groq sometimes sets
        # finish_reason="stop" even when tool_calls are present.
        if choice.message.tool_calls:
            for tc in choice.message.tool_calls:
                tool_calls.append({
                    "id":   tc.id,
                    "name": tc.function.name,
                    "args": _safe_parse_tool_args(tc.function.arguments),
                })
        _log_call_latency(self.name, model_override or self.model,
                          _time.perf_counter() - _t0, bool(tools))
        _record_usage_shadow(resp, self.name, model_override or self.model,
                             tier=getattr(self, "tier", ""))
        return {
            "text": (choice.message.content or "").strip(),
            "tool_calls": tool_calls,
            "raw": choice.message,
        }

    def supports_vision(self) -> bool:
        # Groq vision-capable models all contain 'vision' in the name
        return "vision" in self.model.lower()


# ─── OpenAI / OpenAI-compatible ──────────────────────────────────────────────

def _message_reasoning(message) -> str:
    """Hidden 'thinking' a reasoning model may return alongside — or instead of —
    visible content, exposed as ``reasoning`` / ``reasoning_content`` on the
    message (or in its extra fields; Ollama's OpenAI-compatible endpoint puts a
    thinking model's reasoning here). Captured for observability, and as a last
    place to find a JSON answer when a thinking model spends its whole budget
    reasoning before emitting any visible content. Best-effort; '' when absent."""
    try:
        for attr in ("reasoning", "reasoning_content"):
            v = getattr(message, attr, None)
            if isinstance(v, str) and v.strip():
                return v
        extra = getattr(message, "model_extra", None)
        if isinstance(extra, dict):
            for key in ("reasoning", "reasoning_content"):
                v = extra.get(key)
                if isinstance(v, str) and v.strip():
                    return v
    except Exception:
        pass
    return ""


# ─── OpenAI Responses-API tool calling (#680) ────────────────────────────────
# Newer OpenAI models (the gpt-5 / gpt-6 generation, e.g. gpt-6-luna) are served
# through the Responses API and REJECT the Chat Completions ``tools`` parameter —
# the request comes back with a 400 that names the ``tools``/``tool_choice``
# parameter or points at the Responses endpoint. The old behaviour read that as
# "this model can't call tools", silently dropped every tool, and answered in
# prose ("0 tool(s) available") — so JARVIS could no longer control the home
# (#680). These helpers let the provider re-issue the SAME tools-bearing turn on
# the Responses API, which such models DO support, and translate the request and
# reply back into the Chat-Completions shapes the agent loop already speaks, so
# nothing above the provider has to change. Models proven to need this are cached
# process-wide so later turns skip the doomed Chat Completions attempt.
_RESPONSES_API_MODELS: set[str] = set()


def _openai_wants_responses_api(exc: Exception) -> bool:
    """True when a Chat Completions 400 means "use the Responses API / this model
    doesn't accept the ``tools`` parameter here" — i.e. the model CAN call tools,
    just via a different request shape. Distinct from a genuine no-tool-capability
    model (:func:`agent._is_tool_unsupported_error`), which should answer in prose.

    Matches either an explicit Responses-API pointer or a parameter-level rejection
    that NAMES the ``tools`` / ``tool_choice`` parameter (quoted, as OpenAI formats
    it), so an unquoted "tool calling is not supported with this model" from a
    truly tool-less model does NOT route here (it would just fail on Responses too).
    """
    s = str(exc).lower()
    if ("responses api" in s or "responses.create" in s or "/v1/responses" in s
            or "use the responses" in s or "in the responses endpoint" in s
            or "only supported in the responses" in s
            or "supported in the responses api" in s):
        return True
    param_reject = ("unsupported parameter" in s or "unsupported_parameter" in s
                    or "not supported with this model" in s
                    or "is not supported in" in s)
    names_tools = ("'tools'" in s or '"tools"' in s
                   or "'tool_choice'" in s or '"tool_choice"' in s
                   or "parameter: 'tools'" in s or "parameter `tools`" in s)
    return bool(param_reject and names_tools)


def _rget(obj: Any, key: str, default: Any = None) -> Any:
    """Read ``key`` off an SDK object (attribute) or a plain dict (item). The
    Responses SDK returns typed objects; fakes and raw JSON return dicts."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _stringify_content(content: Any) -> str:
    """Flatten a Chat-Completions ``content`` (str, or a list of typed parts) to
    plain text for a Responses ``input`` message. Tool-use turns are text; a
    multimodal part with no text is dropped (the Responses path is only taken for
    a tools rejection, an edge where text fidelity is what matters)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        parts = []
        for p in content:
            if isinstance(p, dict):
                t = p.get("text")
                if t:
                    parts.append(str(t))
            elif isinstance(p, str):
                parts.append(p)
        return "\n".join(parts)
    return str(content)


def _responses_tools_from_chat(tools: Optional[list]) -> list:
    """Translate Chat-Completions tool schemas (``{"type":"function","function":
    {name,description,parameters}}``) into the Responses API's FLAT function shape
    (``{"type":"function","name",...}``). A tool already in the flat shape, or any
    non-function tool, is passed through unchanged."""
    out: list = []
    for t in tools or []:
        if not isinstance(t, dict):
            continue
        fn = t.get("function")
        if t.get("type") == "function" and isinstance(fn, dict):
            entry = {
                "type": "function",
                "name": fn.get("name"),
                "description": fn.get("description") or "",
                "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
            }
            if fn.get("strict") is not None:
                entry["strict"] = fn["strict"]
            out.append(entry)
        else:
            out.append(t)
    return out


def _responses_input_from_messages(messages: Optional[list]) -> list:
    """Translate Chat-Completions ``messages`` into Responses API ``input`` items,
    preserving the tool-call round-trip so a multi-step agentic loop keeps working:

    * ``role: tool`` → ``function_call_output`` keyed by the originating ``call_id``;
    * an assistant turn carrying ``tool_calls`` → one ``function_call`` item per
      call (same ``call_id``), plus any assistant note as a message;
    * every other turn → a plain ``{role, content}`` message with text content.
    """
    out: list = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        tool_calls = m.get("tool_calls")
        if role == "tool":
            out.append({
                "type": "function_call_output",
                "call_id": m.get("tool_call_id") or m.get("id") or "",
                "output": content if isinstance(content, str)
                else (json.dumps(content) if content is not None else ""),
            })
            continue
        if role == "assistant" and tool_calls:
            note = content if isinstance(content, str) else _stringify_content(content)
            if note and note.strip():
                out.append({"role": "assistant", "content": note})
            for tc in tool_calls:
                fn = (tc.get("function") or {}) if isinstance(tc, dict) else {}
                args = fn.get("arguments")
                if not isinstance(args, str):
                    args = json.dumps(args or {})
                out.append({
                    "type": "function_call",
                    "call_id": (tc.get("id") if isinstance(tc, dict) else "") or "",
                    "name": fn.get("name") or "",
                    "arguments": args,
                })
            continue
        out.append({"role": role or "user", "content": _stringify_content(content)})
    return out


def _parse_responses_result(resp: Any) -> dict:
    """Turn a Responses API result into the same dict the Chat Completions path
    returns (``text`` / ``tool_calls`` / ``raw`` / ``finish_reason`` / ``reasoning``),
    reading the ``output`` item list defensively across SDK objects and dicts."""
    text_parts: list[str] = []
    tool_calls: list[dict] = []
    for item in (_rget(resp, "output") or []):
        itype = _rget(item, "type")
        if itype == "function_call":
            tool_calls.append({
                "id": _rget(item, "call_id") or _rget(item, "id") or "",
                "name": _rget(item, "name") or "",
                "args": _safe_parse_tool_args(_rget(item, "arguments")),
            })
        elif itype in ("message", None):
            content = _rget(item, "content")
            if isinstance(content, str):
                text_parts.append(content)
            elif isinstance(content, (list, tuple)):
                for c in content:
                    if _rget(c, "type") in ("output_text", "text", "input_text", None):
                        t = _rget(c, "text")
                        if t:
                            text_parts.append(str(t))
    text = "".join(text_parts).strip()
    if not text:
        ot = _rget(resp, "output_text")
        if isinstance(ot, str):
            text = ot.strip()
    status = _rget(resp, "status")
    return {
        "text": text,
        "tool_calls": tool_calls,
        "raw": resp,
        "finish_reason": "stop" if status in (None, "completed") else str(status),
        "reasoning": _message_reasoning(resp),
    }


class OpenAIProvider(LLMProvider):
    """OpenAI, Azure OpenAI, or any OpenAI-compatible endpoint (Ollama, vLLM, etc)."""
    name = "openai"

    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None):
        super().__init__(api_key, model, base_url)
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError(
                "openai package not installed — `pip install openai`"
            ) from exc
        kwargs = {"api_key": api_key or "not-required",
                  "timeout": PROVIDER_HTTP_TIMEOUT_S,
                  "max_retries": PROVIDER_MAX_RETRIES}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = OpenAI(**kwargs)

    def chat(self, messages, tools=None, max_tokens=512, temperature=0.7, model_override=None,
              thinking=None, run_state=None):
        model = model_override or self.model
        # #680: a model already proven to need the Responses API for tools skips
        # the doomed Chat Completions attempt on every later turn.
        if tools and model in _RESPONSES_API_MODELS:
            return self._chat_via_responses(
                messages, tools, max_tokens, temperature, model, thinking)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        extra = self._extra_body(thinking)
        if extra:
            kwargs["extra_body"] = extra
        import time as _time
        _t0 = _time.perf_counter()
        for _attempt in range(3):
            try:
                resp = self._client.chat.completions.create(**kwargs)
                break
            except Exception as exc:
                # Newer reasoning models may reject both legacy parameters;
                # adapt each one once without maintaining a model-name list.
                msg = str(exc).lower()
                if ("max_tokens" in kwargs and "max_tokens" in msg
                        and "max_completion_tokens" in msg):
                    kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
                    continue
                if ("temperature" in kwargs and "temperature" in msg
                        and ("unsupported" in msg or "deprecated" in msg)):
                    kwargs.pop("temperature", None)
                    continue
                if tools and _openai_wants_responses_api(exc):
                    # #680: the model rejects the Chat Completions ``tools``
                    # parameter — it's a Responses-API model (e.g. gpt-6-luna).
                    # Re-issue the SAME tools-bearing turn on the Responses API
                    # (which it DOES support) and remember it so later turns go
                    # straight there instead of silently dropping every tool.
                    _RESPONSES_API_MODELS.add(model)
                    _LOGGER.info(
                        "OpenAI model '%s' rejects Chat Completions tools — "
                        "re-issuing on the Responses API", model)
                    return self._chat_via_responses(
                        messages, tools, max_tokens, temperature, model, thinking)
                raise
        choice = resp.choices[0]
        if (not choice.message.tool_calls and not (choice.message.content or "").strip()
                and getattr(choice, "finish_reason", None) == "length"):
            # A reasoning model can spend its whole token budget on hidden thinking
            # before ever emitting visible content — a modest budget is exhausted
            # by reasoning, leaving nothing to show and no error. Retry once with
            # far more room. Covers the OpenAI path (max_completion_tokens) AND the
            # local path (max_tokens) — e.g. a thinking Gemma served through
            # Ollama's OpenAI-compatible API, which returns empty content exactly
            # this way even when asked to skip thinking.
            budget_key = ("max_completion_tokens" if "max_completion_tokens" in kwargs
                          else "max_tokens" if "max_tokens" in kwargs else None)
            if budget_key:
                kwargs[budget_key] = max(int(kwargs[budget_key]) * 4, 2048)
                resp = self._client.chat.completions.create(**kwargs)
                choice = resp.choices[0]
        tool_calls = []
        # Check message.tool_calls directly — some providers set
        # finish_reason="stop" even when tool_calls are present.
        if choice.message.tool_calls:
            for tc in choice.message.tool_calls:
                tool_calls.append({
                    "id":   tc.id,
                    "name": tc.function.name,
                    "args": _safe_parse_tool_args(tc.function.arguments),
                })
        _log_call_latency(self.name, model_override or self.model,
                          _time.perf_counter() - _t0, bool(tools))
        _record_usage_shadow(resp, self.name, model_override or self.model,
                             tier=getattr(self, "tier", ""))
        return {
            "text": (choice.message.content or "").strip(),
            "tool_calls": tool_calls,
            "raw": choice.message,
            "finish_reason": getattr(choice, "finish_reason", None),
            "reasoning": _message_reasoning(choice.message),
        }

    def supports_streaming(self) -> bool:
        return True

    def _stream_context(self):
        """Context manager held for the lifetime of an active stream. Default is
        a no-op; OllamaProvider overrides it with its concurrency-gate slot so a
        streamed voice turn counts against the same gate as a blocking call."""
        return contextlib.nullcontext()

    def _open_stream(self, kwargs: dict):
        """Open the streaming completion. A hook so OllamaProvider can add its
        503 backoff without re-implementing the delta loop."""
        return self._client.chat.completions.create(**kwargs)

    def chat_stream(self, messages, tools=None, max_tokens=512, temperature=0.7,
                    model_override=None, thinking=None, run_state=None):
        model = model_override or self.model
        # The Responses-API repair and the reasoning-empty retry live in chat();
        # for such a model stream via the whole-answer fallback so none is lost.
        if tools and model in _RESPONSES_API_MODELS:
            yield from LLMProvider.chat_stream(
                self, messages, tools, max_tokens, temperature, model_override,
                thinking, run_state)
            return
        kwargs: dict[str, Any] = {
            "model": model, "messages": messages, "max_tokens": max_tokens,
            "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        extra = self._extra_body(thinking)
        if extra:
            kwargs["extra_body"] = extra
        import time as _time
        import types as _types
        _t0 = _time.perf_counter()
        text_parts: list[str] = []
        tool_acc: dict[int, dict] = {}
        finish_reason = None
        usage = None
        started = False
        # Hold the stream context (Ollama's gate slot) ONLY while actually
        # streaming — entered/exited by hand so the whole-answer fallback below
        # runs OUTSIDE it (chat() self-gates, so wrapping it would double-count /
        # risk a nested-gate wait). The finally releases the slot even on an early
        # close (a barge-in that stops consuming raises GeneratorExit at the yield).
        ctx = self._stream_context()
        entered = False
        try:
            ctx.__enter__()
            entered = True
        except Exception:
            entered = False
        try:
            try:
                stream = self._open_stream(kwargs)
            except Exception:
                stream = None
            if stream is not None:
                for chunk in stream:
                    if getattr(chunk, "usage", None) is not None:
                        usage = chunk.usage
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    ch0 = choices[0]
                    if getattr(ch0, "finish_reason", None):
                        finish_reason = ch0.finish_reason
                    delta = getattr(ch0, "delta", None)
                    if delta is None:
                        continue
                    piece = getattr(delta, "content", None)
                    if piece:
                        if not started:
                            started = True
                            _log_first_audio_latency(
                                self.name, model, _time.perf_counter() - _t0,
                                tier=getattr(self, "tier", ""))
                        text_parts.append(piece)
                        yield {"type": "text", "delta": piece}
                    for tc in (getattr(delta, "tool_calls", None) or []):
                        idx = getattr(tc, "index", 0) or 0
                        slot = tool_acc.setdefault(
                            idx, {"id": None, "name": None, "args": ""})
                        if getattr(tc, "id", None):
                            slot["id"] = tc.id
                        fn = getattr(tc, "function", None)
                        if fn is not None:
                            if getattr(fn, "name", None):
                                slot["name"] = fn.name
                            if getattr(fn, "arguments", None):
                                slot["args"] += fn.arguments
            # (an exception inside the loop propagates — a mid-stream break keeps
            # whatever partial text already streamed; see below)
        except Exception:
            pass
        finally:
            if entered:
                try:
                    ctx.__exit__(None, None, None)
                except Exception:
                    pass
        if not started and not tool_acc:
            # Nothing streamed (couldn't start, or the server rejected the stream
            # params) — fall back to the robust whole-answer path, now ungated.
            yield from LLMProvider.chat_stream(
                self, messages, tools, max_tokens, temperature, model_override,
                thinking, run_state)
            return
        tool_calls = []
        for idx in sorted(tool_acc):
            slot = tool_acc[idx]
            if slot.get("name"):
                tool_calls.append({"id": slot.get("id"), "name": slot["name"],
                                   "args": _safe_parse_tool_args(slot.get("args") or "")})
        _log_call_latency(self.name, model, _time.perf_counter() - _t0, bool(tools))
        if usage is not None:
            try:
                _record_usage_shadow(_types.SimpleNamespace(usage=usage), self.name,
                                     model, tier=getattr(self, "tier", ""))
            except Exception:
                pass
        yield {"type": "final", "result": {
            "text": "".join(text_parts).strip(),
            "tool_calls": tool_calls,
            "raw": None,
            "finish_reason": finish_reason,
            "reasoning": "",
        }}

    def _chat_via_responses(self, messages, tools, max_tokens, temperature,
                            model, thinking=None):
        """Issue a tools-bearing turn on the OpenAI Responses API and return the
        SAME dict shape :meth:`chat` returns, so the agent's tool loop is unchanged
        (#680). Used for models that reject the Chat Completions ``tools`` param.

        Raises an actionable error when the installed ``openai`` package predates
        the Responses API (``client.responses``), so the failure is a clear
        "update / pick a tool-capable model" message rather than a silent
        tool-less degradation."""
        responses = getattr(self._client, "responses", None)
        if responses is None or not hasattr(responses, "create"):
            raise RuntimeError(
                f"model '{model}' requires the OpenAI Responses API for tool "
                f"calling, but the installed openai package is too old (needs "
                f">= 1.66). Update the integration's dependencies, or select a "
                f"tool-capable Chat Completions model."
            )
        kwargs: dict[str, Any] = {
            "model": model,
            "input": _responses_input_from_messages(messages),
            "max_output_tokens": max_tokens,
            "temperature": temperature,
            "tools": _responses_tools_from_chat(tools),
            "tool_choice": "auto",
        }
        extra = self._extra_body(thinking)
        if extra:
            kwargs["extra_body"] = extra
        import time as _time
        _t0 = _time.perf_counter()
        for _attempt in range(3):
            try:
                resp = responses.create(**kwargs)
                break
            except Exception as exc:
                # Mirror the Chat Completions path: adapt a rejected parameter once
                # each rather than keeping a per-model list. A reasoning model may
                # reject a non-default temperature or the tool_choice hint.
                msg = str(exc).lower()
                if ("temperature" in kwargs and "temperature" in msg
                        and ("unsupported" in msg or "does not support" in msg
                             or "deprecated" in msg)):
                    kwargs.pop("temperature", None)
                    continue
                if ("tool_choice" in kwargs and "tool_choice" in msg
                        and ("unsupported" in msg or "not supported" in msg)):
                    kwargs.pop("tool_choice", None)
                    continue
                if ("max_output_tokens" in kwargs and "max_output_tokens" in msg
                        and ("unsupported" in msg or "unknown" in msg
                             or "unexpected" in msg)):
                    kwargs.pop("max_output_tokens", None)
                    continue
                raise
        result = _parse_responses_result(resp)
        _log_call_latency(self.name, model, _time.perf_counter() - _t0, bool(tools))
        _record_usage_shadow(resp, self.name, model, tier=getattr(self, "tier", ""))
        return result

    def _extra_body(self, thinking: Optional[bool] = None) -> dict:
        """Provider-specific request extras. Empty for vanilla OpenAI."""
        return {}

    def supports_vision(self) -> bool:
        # Modern OpenAI models all support vision; Ollama varies by model;
        # most Gemini models are multimodal; LLaVA supports vision locally
        vision_models = (
            "gpt-4", "gpt-5", "llava", "vision",
            "gemini-2", "gemini-3", "gemini-flash", "gemini-pro",
        )
        return any(v in self.model.lower() for v in vision_models)


# ─── Gemma native function-calling recovery ──────────────────────────────────
# Gemma 3/4 emit function calls in Google's OWN token format, not OpenAI JSON:
#   <|tool_call>call:NAME{arg:<|"|>value<|"|>,num:15}<tool_call|>
# (ai.google.dev/gemma/docs/capabilities/text/function-calling-gemma4). When
# served through Ollama's OpenAI-compatible API, Ollama may present the tools but
# NOT parse this native output back into `tool_calls` — so the call lands in the
# message *content* and a naive caller sees "no tool call". These helpers recover
# it: Gemma's documented format is authoritative, and we tolerate the
# special-token-stripped form Ollama's decoder can leave behind
# (``call:NAME{...}`` with the <|...|> markers removed). Gated on the call naming
# a DECLARED tool, so ordinary prose can't masquerade as a call.

# <|tool_call> … <tool_call|>, tolerating minor delimiter variants Ollama emits.
def _safe_parse_tool_args(raw):
    """Decode a provider tool-call's ``arguments`` into a dict without crashing the
    turn. Accepts an already-parsed dict, parses a JSON string, falls back to the
    first balanced ``{...}`` object in a noisy payload, and logs + returns ``{}``
    on anything unparseable or non-dict (a malformed arg must not abort the call)."""
    if isinstance(raw, dict):
        return raw
    if raw is None or raw == "":
        return {}
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except Exception:
        pass
    try:
        start = raw.index("{")
        depth = 0
        for k in range(start, len(raw)):
            if raw[k] == "{":
                depth += 1
            elif raw[k] == "}":
                depth -= 1
                if depth == 0:
                    val = json.loads(raw[start:k + 1])
                    return val if isinstance(val, dict) else {}
    except Exception:
        pass
    _LOGGER.warning("tool-call args not a parseable JSON object; ignoring: %r",
                    str(raw)[:120])
    return {}


# We match only the call PREFIX (up to the opening ``{``) and then balance-scan
# the argument object with a recursive-descent parser below, so arbitrarily nested
# ``{...}`` / ``[...]`` (a create_automation with nested trigger/action lists) parse
# into real Python structures instead of truncating at the first ``}`` the way a
# non-greedy ``\{(.*?)\}`` regex did. Tolerates the <|tool_call> wrapper, the bare
# ``call:NAME{`` form, and the special-token-stripped form.
_GEMMA_CALL_PREFIX = re.compile(r"(?:<\|?tool_call\|?>\s*)?call:(\w+)\s*\{")
_GEMMA_STR = '<|"|>'


def _gemma_cast(v: str):
    """Cast a Gemma bareword value the way Google's reference parser does."""
    s = (v or "").strip()
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "none"):
        return None
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    return s.strip("'\"")


def _gm_skip_ws(s: str, i: int) -> int:
    n = len(s)
    while i < n and s[i] in " \t\r\n":
        i += 1
    return i


def _gm_string_json(s: str, i: int):
    """Parse a ``"..."`` JSON string with escapes starting at ``s[i] == '"'``.
    Returns (value, next_index); best-effort (never raises) on an unterminated
    string."""
    i += 1
    n = len(s)
    buf = []
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n:
            buf.append({"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f"}
                       .get(s[i + 1], s[i + 1]))
            i += 2
            continue
        if c == '"':
            return "".join(buf), i + 1
        buf.append(c)
        i += 1
    return "".join(buf), i


def _gm_value(s: str, i: int):
    """Parse one value (object, array, Gemma/JSON string, or scalar) starting at
    ``i`` → (value, next_index)."""
    i = _gm_skip_ws(s, i)
    n = len(s)
    if i >= n:
        return None, i
    if s.startswith(_GEMMA_STR, i):                 # <|"|>…<|"|> Gemma string
        j = s.find(_GEMMA_STR, i + len(_GEMMA_STR))
        if j == -1:
            return s[i + len(_GEMMA_STR):], n
        return s[i + len(_GEMMA_STR):j], j + len(_GEMMA_STR)
    c = s[i]
    if c == "{":
        return _gm_object(s, i)
    if c == "[":
        return _gm_array(s, i)
    if c == '"':
        return _gm_string_json(s, i)
    j = i                                           # bareword / number / bool / null
    while j < n and s[j] not in ",}]":
        j += 1
    return _gemma_cast(s[i:j]), j


def _gm_array(s: str, i: int):
    i += 1                                          # past '['
    n = len(s)
    out = []
    while True:
        i = _gm_skip_ws(s, i)
        if i >= n or s[i] == "]":
            return out, (i + 1 if i < n else i)
        if s[i] == ",":
            i += 1
            continue
        val, i = _gm_value(s, i)
        out.append(val)


def _gm_object(s: str, i: int):
    i += 1                                          # past '{'
    n = len(s)
    out: dict = {}
    while True:
        i = _gm_skip_ws(s, i)
        if i >= n or s[i] == "}":
            return out, (i + 1 if i < n else i)
        if s[i] == ",":
            i += 1
            continue
        if s[i] == '"':
            key, i = _gm_string_json(s, i)
        elif s.startswith(_GEMMA_STR, i):
            key, i = _gm_value(s, i)
        else:
            j = i
            while j < n and s[j] not in ":,}":
                j += 1
            key, i = s[i:j].strip(), j
        i = _gm_skip_ws(s, i)
        if i < n and s[i] == ":":
            i += 1
        val, i = _gm_value(s, i)
        if key != "" and key is not None:
            out[str(key)] = val


def parse_gemma_tool_calls(text: str, tool_names: Optional[set] = None):
    """Recover Gemma-native function calls from model text. Returns
    ``(tool_calls, cleaned_text)`` — tool_calls in the standard
    ``[{"id","name","args"}]`` shape, ``args`` a real (possibly nested) dict, and
    the text with the call syntax removed. Empty list (text unchanged) when none is
    found. Never raises: a malformed or truncated call is skipped cleanly."""
    if not text:
        return [], text
    calls = []
    spans = []
    last_end = -1
    for m in _GEMMA_CALL_PREFIX.finditer(text):
        if m.start() < last_end:
            continue                                # inside an already-parsed call
        name = m.group(1)
        brace = m.end() - 1                         # the opening '{'
        try:
            args, end = _gm_object(text, brace)
        except Exception:                           # pragma: no cover - defensive
            continue
        if not isinstance(args, dict):
            continue
        if tool_names and name not in tool_names:
            continue
        tail = end
        mt = re.match(r"\s*<\|?/?tool_call\|?>", text[end:])
        if mt:
            tail = end + mt.end()
        calls.append({"id": f"gemma_call_{len(calls)}", "name": name, "args": args})
        spans.append((m.start(), tail))
        last_end = tail
    if not calls:
        return [], text
    cleaned = text
    for s, e in sorted(spans, reverse=True):
        cleaned = cleaned[:s] + cleaned[e:]
    # Drop any stray Gemma tool/turn markers left in the user-facing reply.
    cleaned = re.sub(r'<\|?/?tool_(?:call|response)\|?>|<\|?/?turn\|?>|<\|"\|>',
                     "", cleaned).strip()
    return calls, cleaned


def _is_ollama_toolparse_error(exc) -> bool:
    """Whether an Ollama error is the known Gemma tool-call argument-parsing bug
    (unescaped quotes in args, chiefly on 26b/31b), rather than a connectivity or
    model-not-found failure."""
    msg = str(exc).lower()
    return (("object key" in msg or "invalid character" in msg
             or "unmarshal" in msg or "cannot unmarshal" in msg)
            and ("tool" in msg or "object key" in msg or "invalid character" in msg))


_OLLAMA_TOOLPARSE_WARNED = False


def _warn_ollama_toolparse_once(model: str) -> None:
    """Log the Gemma/Ollama tool-parse bug + remedy once per process."""
    global _OLLAMA_TOOLPARSE_WARNED
    if _OLLAMA_TOOLPARSE_WARNED:
        return
    _OLLAMA_TOOLPARSE_WARNED = True
    hint = (f"Ollama failed to parse a Gemma tool call for model '{model}'. This "
            "is a known Ollama bug with larger Gemma 4 models (26b/31b) on older "
            "builds — update Ollama (>= 0.12) to fix native tool calling. JARVIS "
            "is falling back to its JSON-action path for now.")
    _LOGGER.warning(hint)
    try:
        from .websocket import jarvis_log
        jarvis_log("WARNING", hint)
    except Exception:
        pass


# ─── Ollama (local, self-hosted) ─────────────────────────────────────────────
# Tuning for local inference: keep the model resident so we don't pay the
# load-into-VRAM cost on every call; raise the context window well above
# Ollama's 2048 default (JARVIS's system prompt + knowledge + history need the
# room, and a too-small window silently truncates); and allow a generous
# timeout since the first token can lag while a cold model loads.
OLLAMA_KEEP_ALIVE = "30m"
# Keep-warm pin (MCU latency work): the periodic warmer (ollama_warm.py) sends
# this keep_alive so a tiny no-op completion loads JARVIS's exact model and holds
# it in VRAM indefinitely (-1), making the user's first real turn warm instead of
# a multi-minute cold load. A cold 26B load can outlast the normal request budget,
# so the warm call gets a generous timeout of its own.
OLLAMA_WARM_KEEP_ALIVE = -1
OLLAMA_WARM_TIMEOUT = 600.0
OLLAMA_NUM_CTX = 8192
OLLAMA_TIMEOUT = 120.0  # seconds

# ── Ollama overload resilience (503 "server busy") ───────────────────────────
# Ollama serves a bounded number of requests at once and queues the rest; when
# that queue overruns it answers HTTP 503 "server busy, please try again.
# maximum pending requests exceeded". JARVIS fans out many local calls — one per
# camera for vision, plus classifier / reasoning / review / embeddings — which
# can overrun a modest Ollama queue. On the conversation path a 503 counts as a
# failure, and two in a row trip the connectivity breaker OPEN → JARVIS drops to
# local-only mode and refuses anything that needs the LLM. Two defences, both
# Ollama-only (cloud backends untouched) and best-effort (any internal fault
# degrades to the prior behaviour):
#   1. a process-wide concurrency gate caps how many Ollama calls JARVIS keeps in
#      flight, so it stops overrunning the server's queue at the source;
#   2. a short bounded backoff retries a transient 503 instead of surfacing it as
#      a hard failure that would trip the breaker.
# The gate ceiling is generous so it never throttles ordinary use — it only
# clips a runaway fan-out — and is configurable via ``ollama_max_concurrency``
# (<= 0 → unlimited, the old behaviour).
OLLAMA_MAX_CONCURRENCY_DEFAULT = 8
# If every in-flight slot stays busy this long, stop waiting and proceed ungated
# rather than tie up a Home Assistant executor thread indefinitely (issue #378);
# the 503 backoff below is the remaining safety net.
OLLAMA_GATE_WAIT_CAP_S = 10.0
OLLAMA_BUSY_MAX_RETRIES = 3
OLLAMA_BUSY_BACKOFF_BASE_S = 0.25
OLLAMA_BUSY_BACKOFF_CAP_S = 1.5


def _ollama_backoff_delay(attempt: int) -> float:
    """Capped exponential backoff for a transient Ollama 503 ("server busy"),
    the single source of truth for both the chat round-trip
    (``_run_with_ollama_resilience``) and the stream-open (``_open_stream``)
    paths — previously duplicated (#923). ``attempt`` is 0-based.

    The result is strictly bounded by ``OLLAMA_BUSY_BACKOFF_CAP_S`` and the retry
    count by ``OLLAMA_BUSY_MAX_RETRIES``. Both callers run in an executor worker
    thread (``chat``/``chat_stream`` are dispatched via
    ``hass.async_add_executor_job``), never on the event loop, and only while
    holding an ``_OLLAMA_GATE`` concurrency slot — so even a 503 storm can hold a
    worker for only a bounded time, matching the issue #378 hardening design
    (bounded per-request waits + a concurrency cap)."""
    return min(OLLAMA_BUSY_BACKOFF_BASE_S * (2 ** max(0, attempt)),
               OLLAMA_BUSY_BACKOFF_CAP_S)

_OLLAMA_BUSY_MARKERS = (
    "server busy",
    "maximum pending requests",
    "pending requests exceeded",
    "please try again",
)


def _is_ollama_busy_error(exc) -> bool:
    """True if ``exc`` is a *transient* Ollama overload (HTTP 503 "server busy /
    maximum pending requests exceeded") that clears as in-flight requests drain —
    as opposed to a hard failure (auth, bad model, connection refused). Matches
    the 503 status and/or Ollama's busy text, defensively (status attr names vary
    across client versions)."""
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    if status == 503:
        return True
    msg = str(getattr(exc, "message", "") or exc).lower()
    if "503" in msg and any(m in msg for m in ("busy", "pending", "try again")):
        return True
    return any(m in msg for m in _OLLAMA_BUSY_MARKERS)


def _configured_ollama_concurrency() -> int:
    """The in-flight ceiling for Ollama calls, from ``ollama_max_concurrency``
    (default :data:`OLLAMA_MAX_CONCURRENCY_DEFAULT`). ``<= 0`` means unlimited.
    Best-effort: any config fault falls back to the default."""
    try:
        from . import jarvis_config
        n = int(jarvis_config.get("ollama_max_concurrency",
                                  OLLAMA_MAX_CONCURRENCY_DEFAULT))
        return n if n > 0 else 0
    except Exception:
        return OLLAMA_MAX_CONCURRENCY_DEFAULT


class _OllamaConcurrencyGate:
    """Process-wide limiter on concurrent Ollama HTTP calls. The ceiling is read
    fresh on each acquire (so a config change takes effect without a restart, and
    tests can set it) via :func:`_configured_ollama_concurrency`. A ceiling of 0
    means unlimited — :meth:`slot` is then a no-op. Waiting for a slot is capped
    (:data:`OLLAMA_GATE_WAIT_CAP_S`): past the cap the call proceeds ungated so a
    stuck request can never deadlock the gate or hold an executor thread forever
    (issue #378). Entirely best-effort."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._in_flight = 0

    @contextlib.contextmanager
    def slot(self):
        acquired = False
        try:
            limit = _configured_ollama_concurrency()
            if limit > 0:
                with self._cond:
                    deadline = time.monotonic() + OLLAMA_GATE_WAIT_CAP_S
                    while self._in_flight >= limit:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break  # proceed ungated rather than block forever
                        self._cond.wait(remaining)
                    self._in_flight += 1
                    acquired = True
        except Exception:  # noqa: BLE001 — throttling must never break a call
            acquired = False
        try:
            yield
        finally:
            if acquired:
                try:
                    with self._cond:
                        self._in_flight -= 1
                        self._cond.notify()
                except Exception:  # noqa: BLE001
                    pass


_OLLAMA_GATE = _OllamaConcurrencyGate()


def _run_with_ollama_resilience(call):
    """Run ``call`` — a zero-arg thunk performing one Ollama chat round-trip —
    under the concurrency gate with a short bounded backoff on a transient 503
    "server busy". A non-busy error propagates immediately; the last 503
    propagates once the retries are spent (so a genuinely saturated server still
    fails rather than hanging). Kept provider-free so the policy is unit-testable
    without an HTTP client."""
    last_busy: Optional[Exception] = None
    with _OLLAMA_GATE.slot():
        for attempt in range(OLLAMA_BUSY_MAX_RETRIES + 1):
            try:
                return call()
            except Exception as exc:  # noqa: BLE001 — re-raised unless it's a 503
                if attempt < OLLAMA_BUSY_MAX_RETRIES and _is_ollama_busy_error(exc):
                    last_busy = exc
                    delay = _ollama_backoff_delay(attempt)
                    _LOGGER.debug(
                        "Ollama busy (503) — backoff %.2fs then retry %d/%d",
                        delay, attempt + 1, OLLAMA_BUSY_MAX_RETRIES)
                    time.sleep(delay)
                    continue
                raise
    if last_busy is not None:  # pragma: no cover — loop returns or raises first
        raise last_busy
    raise RuntimeError("unreachable")  # pragma: no cover


def _normalize_keep_alive(raw) -> object:
    """Normalise an ``ollama_keep_alive`` config value for the Ollama request.

    Ollama accepts ``keep_alive`` as a duration string ("30m", "1h", "0") or a
    number of seconds, where ``-1`` means "keep the model resident indefinitely"
    and ``0`` "unload immediately". Users set this to stop the model unloading
    between turns — e.g. ``-1`` so a local model stays warm (#567). Returns the
    default when unset or blank; passes a bare integer (incl. ``-1`` / ``0``)
    through as an int, and any other string (a duration) through unchanged.
    """
    if raw is None or isinstance(raw, bool):   # bool is an int subclass — skip
        return OLLAMA_KEEP_ALIVE
    if isinstance(raw, (int, float)):
        return int(raw)
    s = str(raw).strip()
    if not s:
        return OLLAMA_KEEP_ALIVE
    try:
        return int(s)                          # "-1" / "0" / "600" → int seconds
    except ValueError:
        return s                               # "30m" / "1h" → duration string


class OllamaProvider(OpenAIProvider):
    """Ollama via its OpenAI-compatible API, tuned for local/self-hosted use."""
    name = "ollama"

    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None):
        super().__init__(api_key or "ollama", model, self._normalize_url(base_url))
        # Local generation (and cold model loads) can outlast the default HTTP
        # timeout — give it room so a slow first token isn't a hard failure.
        try:
            self._client = self._client.with_options(timeout=OLLAMA_TIMEOUT)
        except Exception:
            pass

    @staticmethod
    def _normalize_url(base_url: Optional[str]) -> Optional[str]:
        # Ollama's OpenAI-compatible API lives under ``/v1``. Accept a base URL
        # that omits it — a bare ``host:port`` (…:11434), or a reverse-proxy
        # origin on any port/host with no path (https://ollama.example.com) — and
        # append ``/v1`` so the endpoint is correct. A URL that already carries a
        # path (…/v1, or a proxy subpath like …/ollama) is left untouched, so a
        # deliberate custom path is never clobbered.
        if not base_url:
            return base_url
        trimmed = base_url.strip().rstrip("/")
        if not trimmed:
            return base_url
        try:
            from urllib.parse import urlsplit
            to_parse = trimmed if "://" in trimmed else "http://" + trimmed
            path = urlsplit(to_parse).path or ""
        except Exception:
            path = ""
        if path in ("", "/"):
            return trimmed + "/v1"
        return base_url

    def _extra_body(self, thinking: Optional[bool] = None) -> dict:
        # keep_alive + num_ctx are Ollama extensions passed through the
        # OpenAI-compatible endpoint; harmless no-ops on non-Ollama backends,
        # but only OllamaProvider sends them.
        # think: many local models (gemma3/4, qwen3, deepseek-r1) are
        # reasoning models — their thinking goes to a separate "reasoning"
        # field and "content" stays empty until it finishes. On a small token
        # budget that means an empty answer, so thinking defaults OFF unless
        # the caller opts in (dashboard thinking switch). Harmless on
        # non-reasoning models either way.
        # num_ctx is configurable (ollama_num_ctx) so a larger local model can
        # use a bigger context window; falls back to the default.
        # keep_alive is configurable (ollama_keep_alive) so a user can stop the
        # model unloading between turns — e.g. -1 to hold it in VRAM (#567);
        # falls back to the 30m default.
        num_ctx = OLLAMA_NUM_CTX
        keep_alive = OLLAMA_KEEP_ALIVE
        try:
            from . import jarvis_config
            num_ctx = int(jarvis_config.get("ollama_num_ctx", OLLAMA_NUM_CTX) or OLLAMA_NUM_CTX)
            if num_ctx < 512:
                num_ctx = OLLAMA_NUM_CTX
            keep_alive = _normalize_keep_alive(jarvis_config.get("ollama_keep_alive"))
        except Exception:
            num_ctx = OLLAMA_NUM_CTX
            keep_alive = OLLAMA_KEEP_ALIVE
        return {"keep_alive": keep_alive, "think": bool(thinking),
                "options": {"num_ctx": num_ctx}}

    def supports_thinking(self) -> bool:
        return True

    def supports_tools(self) -> Optional[bool]:
        # Local models vary: llama3.1/qwen3/mistral do function-calling, gemma
        # and many others don't. We can't tell from the model name reliably, so
        # return None — the tool_driver probes once and caches the verdict, and
        # a model that can't call tools transparently gets the JSON-action loop.
        # The probe goes through chat() below, so Gemma's native tool-call format
        # is recovered there before the probe's verdict is taken.
        return None

    def prefers_oneshot_compose(self) -> bool:
        # Local models (Gemma etc.) can emit a tool call but can't reliably drive
        # the agentic search→create loop, so the composer drafts them one-shot.
        return True

    def chat(self, messages, tools=None, max_tokens=512, temperature=0.7, model_override=None,
             thinking=None, run_state=None):
        try:
            # Run the base OpenAI-compatible round-trip under the Ollama overload
            # gate + 503 backoff (self-throttle so a camera-vision fan-out can't
            # overrun Ollama's queue and 503 the voice turn into local-only mode).
            result = _run_with_ollama_resilience(
                lambda: super(OllamaProvider, self).chat(
                    messages, tools, max_tokens, temperature, model_override,
                    thinking, run_state))
        except Exception as exc:
            # A known Ollama bug: on larger Gemma 4 (26b/31b) older Ollama builds
            # fail to escape double quotes inside tool-call arguments and raise
            # "invalid character after object key:value pair" while parsing the
            # model's tool call (github.com/ollama/ollama/issues/15241). Make it
            # VISIBLE with the remedy instead of letting it vanish into the silent
            # JSON fallback, then re-raise so that fallback still runs.
            if tools and _is_ollama_toolparse_error(exc):
                _warn_ollama_toolparse_once(model_override or self.model)
            raise
        # Gemma (3/4) emits calls in Google's native token format, which some
        # Ollama builds leave unparsed in the content (see parse_gemma_tool_calls).
        # When we offered tools but got no OpenAI tool_calls back, recover them
        # from the text so the native tool loop works for Gemma via Ollama.
        if tools and not result.get("tool_calls") and result.get("text"):
            names = {((t or {}).get("function") or {}).get("name")
                     for t in tools if isinstance(t, dict)}
            names.discard(None)
            recovered, cleaned = parse_gemma_tool_calls(result["text"], names)
            if recovered:
                result["tool_calls"] = recovered
                result["text"] = cleaned
                _LOGGER.debug("recovered %d Gemma-native tool call(s) from content",
                              len(recovered))
        return result

    def _stream_context(self):
        # Hold one Ollama concurrency slot for the whole stream — released on
        # exhaustion OR early close (a barge-in that stops consuming), so a
        # streamed voice turn counts against the same gate as a blocking call.
        return _OLLAMA_GATE.slot()

    def _open_stream(self, kwargs):
        # 503 backoff on OPENING the stream only (once tokens flow a 503 can't
        # occur); mirrors _run_with_ollama_resilience without wrapping the
        # generator, whose lifetime the gate slot already covers.
        last_busy = None
        for attempt in range(OLLAMA_BUSY_MAX_RETRIES + 1):
            try:
                return self._client.chat.completions.create(**kwargs)
            except Exception as exc:  # noqa: BLE001 — re-raised unless it's a 503
                if attempt < OLLAMA_BUSY_MAX_RETRIES and _is_ollama_busy_error(exc):
                    last_busy = exc
                    delay = _ollama_backoff_delay(attempt)
                    time.sleep(delay)
                    continue
                raise
        if last_busy is not None:  # pragma: no cover
            raise last_busy
        raise RuntimeError("unreachable")  # pragma: no cover

    def warm(self, model: Optional[str] = None) -> dict:
        """Load & pin a model (+ its exact num_ctx) in Ollama's VRAM so the first
        real turn isn't a cold load (MCU latency work). Defaults to this provider's
        own model; pass ``model`` to warm a second resident model, such as the
        fast-chat tier's small model, on the same server.

        Sends a 1-token no-op completion with an indefinite keep_alive and a
        generous timeout — a cold 26B load can take minutes. Crucially it reuses
        ``_extra_body`` so the warmed instance carries the SAME num_ctx real turns
        use: Ollama keys a resident model by its options, so warming at the right
        context is what makes the actual turn hit a warm model. Best-effort —
        returns a small diagnostics dict and never raises. Called off-loop by the
        keep-warm scheduler (see ollama_warm.py)."""
        import time as _time
        target = (model or self.model)
        body = self._extra_body(thinking=False)
        body["keep_alive"] = OLLAMA_WARM_KEEP_ALIVE          # pin indefinitely
        t0 = _time.perf_counter()
        try:
            client = self._client
            try:
                client = client.with_options(timeout=OLLAMA_WARM_TIMEOUT)
            except Exception:
                pass
            client.chat.completions.create(
                model=target,
                messages=[{"role": "user", "content": "ok"}],
                max_tokens=1, temperature=0.0, extra_body=body,
            )
            return {"ok": True, "ms": int((_time.perf_counter() - t0) * 1000),
                    "model": target}
        except Exception as exc:
            return {"ok": False, "ms": int((_time.perf_counter() - t0) * 1000),
                    "model": target, "error": str(exc)[:200]}


# ─── Gemini (Google GenAI Interactions API) ──────────────────────────────────


# Antigravity preview identifiers select an agent, not a Gemini model. The
# google-genai Interactions API accepts an agent parameter for those identifiers;
# JARVIS currently has no dedicated Antigravity adapter/agent contract, so fail
# explicitly instead of making a malformed model= request.
class UnsupportedProviderConfigurationError(ValueError):
    """Raised when a provider/model combination is explicitly unsupported."""


def _is_antigravity_agent_identifier(value: str) -> bool:
    value = str(value or "").strip().lower()
    return "antigravity" in value and ("preview" in value or value.endswith("-latest"))


class GeminiProvider(LLMProvider):
    """Google Gemini through the native Interactions API.

    JARVIS callers retain OpenAI-shaped messages and tools. This adapter
    translates them at the provider boundary and chains interactions on the
    Gemini server so returned function-call steps retain their signatures.
    """
    name = "gemini"

    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None):
        if _is_antigravity_agent_identifier(model):
            raise UnsupportedProviderConfigurationError(
                f"'{model}' is an Antigravity agent identifier, not a Gemini model. "
                "JARVIS's Gemini provider uses model= with the Interactions API; "
                "select a supported Gemini model or add a dedicated Antigravity adapter."
            )
        super().__init__(api_key, model, base_url)
        try:
            from google import genai
        except ImportError as exc:
            raise RuntimeError(
                "google-genai package not installed — `pip install google-genai`"
            ) from exc
        # Bound every request so a hung/flaky Gemini can't block an executor
        # thread indefinitely (issue #378). Build defensively: if a SDK version
        # rejects a hardening field, fall back so client creation never fails just
        # because the ceiling couldn't be applied.
        try:
            self._client = genai.Client(
                api_key=api_key, http_options=_gemini_http_options(base_url))
        except Exception:
            try:
                opts: dict[str, Any] = {"api_version": "v1beta", "timeout": GEMINI_HTTP_TIMEOUT_MS}
                if base_url:
                    opts["base_url"] = base_url
                self._client = genai.Client(api_key=api_key, http_options=opts)
            except Exception:
                kwargs: dict[str, Any] = {"api_key": api_key}
                if base_url:
                    # Carry the v1beta pin on any path that still passes
                    # http_options; the bare-api_key last-ditch below stays minimal
                    # so client creation never fails over an option the SDK rejects.
                    kwargs["http_options"] = {"api_version": "v1beta", "base_url": base_url}
                self._client = genai.Client(**kwargs)

    def chat(self, messages, tools=None, max_tokens=512, temperature=0.7, model_override=None,
              thinking=None, run_state=None):
        import time as _time

        state = run_state if run_state is not None else {}
        system_instruction = self._system_instruction(messages)
        continuation = self._is_continuation(messages, state)
        previous_messages = state.get("previous_messages", [])
        new_messages = (
            messages[len(previous_messages):]
            if continuation else self._plain_conversation_turns(messages)
        )
        input_items = self._input_items(new_messages)
        if not input_items:
            input_items = self._input_items(self._plain_conversation_turns(messages))

        generation_config: dict[str, Any] = {
            "max_output_tokens": max_tokens,
            "temperature": temperature,
        }
        # Thinking-capable Gemini/Gemma models spend max_output_tokens on
        # internal "thought" steps before any answer text, so JARVIS's small
        # per-call budgets (e.g. vision's 300) can be exhausted by thinking
        # alone — status "incomplete" with empty output_text. The Interactions
        # API takes thinking_level directly on generation_config (NOT nested
        # under a "thinking_config" object — that's the generateContent/REST
        # ThinkingConfig shape, and it's silently dropped here since it isn't
        # a recognised field): "high" to think, "minimal" to (mostly) not.
        # thinking=None (caller has no opinion) leaves it unset entirely so
        # the model applies its own default — some models (e.g. gemini-3.8-
        # flash) 400 on "minimal", so callers that can't tolerate that error
        # (e.g. camera-reasoning) should pass thinking=None rather than False.
        if thinking is True:
            generation_config["thinking_level"] = "high"
        elif thinking is False:
            generation_config["thinking_level"] = "minimal"
        selected_model = model_override or self.model
        if _is_antigravity_agent_identifier(selected_model):
            raise UnsupportedProviderConfigurationError(
                f"'{selected_model}' is an Antigravity agent identifier, not a Gemini model. "
                "Select a supported Gemini model; Antigravity requires a dedicated agent adapter."
            )
        kwargs: dict[str, Any] = {
            "model": selected_model,
            "input": input_items,
            "generation_config": generation_config,
        }
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        if tools:
            kwargs["tools"] = [
                {"type": "function", **tool["function"]}
                for tool in tools
                if tool.get("type") == "function" and tool.get("function")
            ]
        previous_interaction_id = state.get("previous_interaction_id")
        if continuation and previous_interaction_id:
            kwargs["previous_interaction_id"] = previous_interaction_id

        active_generation_config = generation_config
        started = _time.perf_counter()
        attempt_count = 0
        incomplete_retry_s = 0.0   # #725: time spent in the output-budget retry
        from . import turn_budget as _tb

        def _create_interaction(call_kwargs):
            nonlocal attempt_count
            attempt_count += 1
            return self._client.interactions.create(**call_kwargs)

        try:
            resp = _create_interaction(kwargs)
        except Exception as exc:
            # Not every model accepts "minimal" (ai.google.dev/gemini-api/docs/
            # thinking) — some reject it with "thinking level" (space), others
            # with "thinking_level" (field name), so match either.
            exc_msg = str(exc).lower()
            if (thinking is False
                    and ("thinking_level" in exc_msg or "thinking level" in exc_msg)):
                # Fresh dict for the retry — kwargs["generation_config"] must
                # not be mutated in place, or the first (failed) call's
                # recorded/logged config would silently reflect the retry.
                # "low" (not dropping the field) — every model in the
                # thinking-levels table supports it, and omitting it entirely
                # would leave thinking on by default, defeating the toggle.
                retry_config = dict(generation_config, thinking_level="low")
                resp = _create_interaction({**kwargs, "generation_config": retry_config})
                active_generation_config = retry_config
            else:
                raise
        if self._is_incomplete(resp):
            # #725: the output-budget retry is a SECOND provider call. When the
            # turn's overall deadline (threaded in via run_state) has already
            # passed, don't start it — return the incomplete response's partial
            # text rather than risk another full HTTP round-trip the caller no
            # longer has time for. With no deadline set the behaviour is
            # unchanged: retry once, and raise if it's still incomplete.
            if _tb.deadline_passed(state):
                _LOGGER.debug(
                    "Gemini incomplete-response retry skipped — turn deadline "
                    "reached (%s/%s)", self.name, selected_model,
                )
            else:
                _retry_t0 = _time.perf_counter()
                retry_config = dict(
                    active_generation_config,
                    max_output_tokens=max(max_tokens * 4, 2048),
                )
                resp = _create_interaction(
                    {**kwargs, "generation_config": retry_config}
                )
                incomplete_retry_s = _time.perf_counter() - _retry_t0
                if self._is_incomplete(resp):
                    raise RuntimeError(
                        "Gemini interaction remained incomplete after output-budget retry"
                    )
        if self._is_terminal_failure(resp):
            status = self._status_value(resp)
            raise RuntimeError(f"Gemini interaction failed with status: {status}")
        if run_state is not None:
            run_state["previous_interaction_id"] = getattr(resp, "id", None)
            run_state["previous_messages"] = [dict(message) for message in messages]
        tool_calls = []
        for step in getattr(resp, "steps", []) or []:
            if getattr(step, "type", None) == "function_call":
                tool_calls.append({
                    "id": getattr(step, "id", ""),
                    "name": getattr(step, "name", ""),
                    "args": getattr(step, "arguments", {}) or {},
                })
        elapsed = _time.perf_counter() - started
        # #725: feed this call's phase timings to the turn budget via run_state —
        # provider_s is the non-retry provider time, incomplete_retry_s the
        # output-budget retry. The agent loop absorbs these per iteration.
        _tb.record_provider_timing(
            state,
            provider_s=max(0.0, elapsed - incomplete_retry_s),
            incomplete_retry_s=incomplete_retry_s,
            attempts=attempt_count,
        )
        _log_call_latency(
            self.name, selected_model, elapsed, had_tools=bool(tools)
        )
        _LOGGER.debug(
            "Gemini interaction attempts: %s/%s attempts=%d elapsed_ms=%d",
            self.name, selected_model, attempt_count, int(elapsed * 1000),
        )
        _record_usage_shadow(resp, self.name, selected_model,
                             tier=getattr(self, "tier", ""))
        return {
            "text": (getattr(resp, "output_text", "") or "").strip(),
            "tool_calls": tool_calls,
            "raw": resp,
        }

    def supports_vision(self) -> bool:
        return True

    def supports_thinking(self) -> bool:
        return True

    @staticmethod
    def _is_incomplete(response) -> bool:
        return GeminiProvider._status_value(response) == "incomplete"

    @staticmethod
    def _status_value(response) -> str:
        status = getattr(response, "status", None)
        status_value = getattr(status, "value", status)
        return str(status_value or "").lower().rsplit(".", 1)[-1]

    @staticmethod
    def _is_terminal_failure(response) -> bool:
        return GeminiProvider._status_value(response) in {
            "failed", "cancelled", "budget_exceeded",
        }

    @staticmethod
    def _is_continuation(messages: list[dict], run_state: dict[str, Any]) -> bool:
        previous_interaction_id = run_state.get("previous_interaction_id")
        previous_messages = run_state.get("previous_messages", [])
        return bool(previous_interaction_id and len(messages) >= len(previous_messages)
                    and messages[:len(previous_messages)] == previous_messages)

    @staticmethod
    def _plain_conversation_turns(messages: list[dict]) -> list[dict]:
        """Return text/image user turns and plain assistant text for a new interaction.

        JARVIS provides client-managed OpenAI-style history. Replaying its old
        structured tool-call messages as Interaction inputs can make Gemini
        process stale function calls without the server-side signatures it
        expects. Plain transcript turns are safe to preserve as native
        user_input/model_output items; same-run tool continuations use the
        server interaction ID instead.
        """
        turns = []
        for message in messages:
            role = message.get("role")
            plain_assistant = (
                role == "assistant" and not message.get("tool_calls")
                and GeminiProvider._text_content(message.get("content"))
            )
            if role == "user" or plain_assistant:
                turns.append(message)
        return turns

    @staticmethod
    def _system_instruction(messages: list[dict]) -> str:
        return "\n\n".join(
            GeminiProvider._text_content(message.get("content"))
            for message in messages if message.get("role") == "system"
        ).strip()

    @staticmethod
    def _text_content(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(
                part.get("text", "") for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            )
        return str(content or "")

    def _input_items(self, messages: list[dict]) -> list[dict]:
        call_names = {
            call.get("id", ""): (call.get("function", {}) or {}).get("name", "")
            for message in messages if message.get("role") == "assistant"
            for call in message.get("tool_calls", []) or []
        }
        items = []
        for message in messages:
            role = message.get("role")
            if role == "user":
                items.append({"type": "user_input", "content": self._content_parts(message.get("content"))})
            elif role == "assistant" and not message.get("tool_calls"):
                text = self._text_content(message.get("content"))
                if text:
                    items.append({"type": "model_output", "content": [{"type": "text", "text": text}]})
            elif role == "tool":
                call_id = message.get("tool_call_id", "")
                items.append({
                    "type": "function_result",
                    "name": call_names.get(call_id, ""),
                    "call_id": call_id,
                    "result": [{"type": "text", "text": self._text_content(message.get("content"))}],
                })
        return items

    @staticmethod
    def _content_parts(content: Any) -> list[dict]:
        if isinstance(content, str):
            return [{"type": "text", "text": content}]
        if not isinstance(content, list):
            return [{"type": "text", "text": str(content or "")}]
        parts = []
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                parts.append({"type": "text", "text": part.get("text", "")})
            elif part.get("type") == "image_url":
                url = (part.get("image_url") or {}).get("url", "")
                if url.startswith("data:"):
                    header, data = url.split(",", 1)
                    mime_type = header.split(":", 1)[1].split(";", 1)[0]
                    parts.append({"type": "image", "mime_type": mime_type, "data": data})
                elif url:
                    parts.append({"type": "image", "uri": url})
        return parts or [{"type": "text", "text": ""}]


# ─── Anthropic ───────────────────────────────────────────────────────────────

class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None):
        super().__init__(api_key, model, base_url)
        try:
            from anthropic import Anthropic
        except ImportError as exc:
            raise RuntimeError(
                "anthropic package not installed — `pip install anthropic`"
            ) from exc
        kwargs = {"api_key": api_key,
                  "timeout": PROVIDER_HTTP_TIMEOUT_S,
                  "max_retries": PROVIDER_MAX_RETRIES}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = Anthropic(**kwargs)

    def chat(self, messages, tools=None, max_tokens=512, temperature=0.7, model_override=None,
              thinking=None, run_state=None):
        # Anthropic's API splits system vs user/assistant, and uses a different
        # image block format than the OpenAI-style image_url our callers send.
        # It also has no "tool" role: a tool call is an assistant `tool_use`
        # content block, and its result is a `tool_result` block inside a
        # *user* message — our callers (agent.py) build history in OpenAI's
        # shape (assistant.tool_calls + role="tool"), so translate it here
        # rather than push Anthropic-specific shapes up into shared code.
        system = ""
        chat_msgs = []
        for m in messages:
            role = m["role"]
            if role == "system":
                sys_c = m["content"]
                if isinstance(sys_c, list):
                    sys_c = " ".join(
                        p.get("text", "") for p in sys_c
                        if isinstance(p, dict) and p.get("type") == "text"
                    )
                system = sys_c if not system else system + "\n\n" + sys_c
            elif role == "assistant" and m.get("tool_calls"):
                content = []
                text = m.get("content") or ""
                if text:
                    content.append({"type": "text", "text": text})
                for tc in m["tool_calls"]:
                    fn = tc.get("function", {}) or {}
                    args = fn.get("arguments", "{}")
                    try:
                        parsed_args = json.loads(args) if isinstance(args, str) else (args or {})
                    except Exception:
                        parsed_args = {}
                    content.append({
                        "type": "tool_use",
                        "id": tc.get("id", ""),
                        "name": fn.get("name", ""),
                        "input": parsed_args,
                    })
                chat_msgs.append({"role": "assistant", "content": content})
            elif role == "tool":
                tool_result = {
                    "type": "tool_result",
                    "tool_use_id": m.get("tool_call_id", ""),
                    "content": str(m.get("content", "")),
                }
                # Consecutive tool results (multiple calls in one turn) must
                # collapse into ONE user message — Anthropic doesn't allow
                # back-to-back messages with the same role.
                if chat_msgs and self._is_pure_tool_result(chat_msgs[-1]):
                    chat_msgs[-1]["content"].append(tool_result)
                else:
                    chat_msgs.append({"role": "user", "content": [tool_result]})
            else:
                new_content = self._to_anthropic_content(m["content"])
                # A plain user turn (e.g. the iteration-cap summary request)
                # can immediately follow a tool_result user message — merge
                # into it instead of emitting two consecutive "user" messages,
                # which Anthropic rejects.
                if role == "user" and chat_msgs and chat_msgs[-1]["role"] == "user":
                    prev_content = chat_msgs[-1]["content"]
                    if not isinstance(prev_content, list):
                        prev_content = [{"type": "text", "text": prev_content}]
                        chat_msgs[-1]["content"] = prev_content
                    if isinstance(new_content, list):
                        prev_content.extend(new_content)
                    else:
                        prev_content.append({"type": "text", "text": new_content})
                else:
                    chat_msgs.append({"role": role, "content": new_content})

        kwargs: dict[str, Any] = {
            "model": model_override or self.model,
            "system": system,
            "messages": chat_msgs,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            # Anthropic uses a slightly different tool schema
            kwargs["tools"] = [
                {
                    "name": t["function"]["name"],
                    "description": t["function"]["description"],
                    "input_schema": t["function"]["parameters"],
                }
                for t in tools
            ]

        try:
            resp = self._client.messages.create(**kwargs)
        except Exception as exc:
            # Newer Claude models (e.g. claude-sonnet-5) reject `temperature`
            # outright ("temperature is deprecated for this model") rather
            # than just clamping it — retry once without it instead of
            # hardcoding a model list that will always be out of date.
            # Newer `anthropic` SDK releases go further and drop the parameter
            # from Messages.create() entirely, so the call fails client-side
            # with a TypeError ("got an unexpected keyword argument
            # 'temperature'") before any request is sent. Same remedy.
            msg = str(exc).lower()
            if "temperature" in kwargs and "temperature" in msg and (
                    "deprecated" in msg or "unexpected keyword argument" in msg):
                kwargs.pop("temperature", None)
                resp = self._client.messages.create(**kwargs)
            else:
                raise

        text_parts = []
        tool_calls = []
        for block in resp.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append({
                    "id":   block.id,
                    "name": block.name,
                    "args": block.input,
                })
        _record_usage_shadow(resp, self.name, model_override or self.model,
                             tier=getattr(self, "tier", ""))
        return {
            "text": "".join(text_parts).strip(),
            "tool_calls": tool_calls,
            "raw": resp,
        }

    def supports_vision(self) -> bool:
        return True  # all modern Claude models

    @staticmethod
    def _is_pure_tool_result(msg) -> bool:
        """Whether `msg` is a user message made entirely of tool_result
        blocks — the marker for "merge the next tool_result in here too"."""
        c = msg.get("content")
        return (msg.get("role") == "user" and isinstance(c, list) and bool(c)
                and all(isinstance(p, dict) and p.get("type") == "tool_result" for p in c))

    @staticmethod
    def _to_anthropic_content(content):
        """
        Convert OpenAI-style message content to Anthropic's format. Our camera
        pipeline sends images as {"type":"image_url","image_url":{"url":...}};
        Anthropic wants {"type":"image","source":{"type":"base64",...}}.
        Plain strings and text blocks pass through unchanged.
        """
        if isinstance(content, str):
            return content
        if not isinstance(content, list):
            return content
        out = []
        for part in content:
            if not isinstance(part, dict):
                continue
            ptype = part.get("type")
            if ptype == "image_url":
                url = (part.get("image_url") or {}).get("url", "") or ""
                if url.startswith("data:"):
                    try:
                        header, b64 = url.split(",", 1)
                        media_type = header.split(":", 1)[1].split(";", 1)[0] or "image/jpeg"
                    except Exception:
                        media_type, b64 = "image/jpeg", ""
                    out.append({
                        "type": "image",
                        "source": {"type": "base64", "media_type": media_type, "data": b64},
                    })
                elif url:
                    out.append({"type": "image", "source": {"type": "url", "url": url}})
            elif ptype == "text":
                out.append({"type": "text", "text": part.get("text", "")})
            else:
                out.append(part)
        return out


# ─── Registry ────────────────────────────────────────────────────────────────

PROVIDERS = {
    "groq":      GroqProvider,
    "openai":    OpenAIProvider,
    "ollama":    OllamaProvider,    # Ollama's OpenAI-compatible API, tuned local
    "gemini":    GeminiProvider,    # Google GenAI SDK / native Interactions API
    "custom":    OpenAIProvider,    # Any OpenAI-compatible endpoint
    "anthropic": AnthropicProvider,
}


_CLOUD_PROVIDERS = {"groq", "gemini", "openai", "anthropic"}
# Ollama tag syntax: name[:size-tag], e.g. gemma4:26b, llama3.3:70b-instruct.
# No cloud provider uses colon-tagged model ids, which makes this a safe tell.
_OLLAMA_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*:[a-z0-9][a-z0-9._-]*$", re.I)


def normalize_routing(provider_name: str, model: str,
                       base_url: Optional[str]) -> tuple[str, Optional[str], Optional[str]]:
    """
    (provider_name, base_url, correction_note|None). v6.47.1: a colon-tagged
    model (Ollama syntax, e.g. 'gemma4:26b') configured against a cloud
    provider is a settings mismatch that produces confusing 404s from the
    cloud API ('models/gemma4:26b is not found') — the model plainly lives
    on the local Ollama server. Route it there and say so, instead of
    faithfully forwarding a local model name to Google.
    """
    p = (provider_name or "").lower().strip()
    m = (model or "").strip()
    if p in _CLOUD_PROVIDERS and _OLLAMA_TAG_RE.match(m):
        note = (f"model '{m}' uses Ollama tag syntax but provider was "
                f"'{p}' — routing to ollama"
                + ("" if base_url else " (default base URL)"))
        return "ollama", base_url, note
    return p, base_url, None


def create_provider(
    provider_name: str,
    api_key: str,
    model: str,
    base_url: Optional[str] = None,
) -> LLMProvider:
    """
    Factory for provider instances.

    provider_name: 'groq' | 'openai' | 'gemini' | 'ollama' | 'anthropic' | 'custom'
    For 'ollama', set base_url to e.g. 'http://homeassistant.local:11434/v1'
    Gemini uses Google's native Interactions API through the google-genai SDK.
    For 'custom', set base_url to whatever OpenAI-compatible endpoint you want.
    """
    provider_name = provider_name.lower().strip()
    provider_name, base_url, note = normalize_routing(provider_name, model, base_url)
    if note:
        _LOGGER.warning("LLM routing corrected: %s", note)
    cls = PROVIDERS.get(provider_name)
    if cls is None:
        _LOGGER.warning(
            "Unknown LLM provider '%s' — falling back to groq", provider_name
        )
        cls = GroqProvider

    # Default base URLs for provider-specific cases. The default lives in const
    # as the single source of truth, shared with the embeddings layer and the
    # service-health check so they never disagree about a blank-URL Ollama.
    if provider_name == "ollama" and not base_url:
        from .const import DEFAULT_OLLAMA_BASE_URL
        base_url = DEFAULT_OLLAMA_BASE_URL

    try:
        return cls(api_key=api_key, model=model, base_url=base_url)
    except UnsupportedProviderConfigurationError:
        # Explicit configuration errors must reach the caller. Falling back to
        # Groq here would silently route a Gemini slot to the wrong provider.
        raise
    except Exception as exc:
        _LOGGER.error(
            "Failed to create provider '%s' (%s). Falling back to Groq.",
            provider_name, exc,
        )
        return GroqProvider(api_key=api_key, model=model, base_url=None)


def list_providers() -> list[str]:
    """For UI dropdowns."""
    return list(PROVIDERS.keys())


async def async_refresh_main_client(hass, entry) -> None:
    """Rebuild the active Main Agent client after a provider key rotation."""
    from .const import DOMAIN

    entry_id = getattr(entry, "entry_id", None)
    runtime = hass.data.get(DOMAIN, {}).get(entry_id) if entry_id else None
    if not isinstance(runtime, dict):
        return
    from . import ha_secrets, jarvis_config
    from .const import resolve_provider_base_url

    config = await hass.async_add_executor_job(jarvis_config.effective_config, entry)
    provider = config.get("llm_provider", "groq")
    api_key = await ha_secrets.async_get_provider_key(hass, provider)
    client = await hass.async_add_executor_job(
        create_provider,
        provider,
        api_key,
        config.get("model", "openai/gpt-oss-120b"),
        resolve_provider_base_url(config, provider),
    )
    # Preserve the telemetry tier so post-refresh calls aren't recorded as
    # "unknown" (this rebuilds the Main Agent / conversation client).
    try:
        client.tier = "conversation"
    except Exception:
        pass
    runtime["client"] = client
    client_ref = runtime.get("client_ref")
    if isinstance(client_ref, dict):
        client_ref["client"] = client
    sentinel = runtime.get("sentinel")
    if sentinel is not None:
        sentinel._groq = client


# ─── v5.2 Tiered provider selection (observer mode) ──────────────────────────
#
# Observer mode uses three distinct LLM tiers:
#   - classifier: called often, must be cheap + fast (Flash-Lite)
#   - reasoning:  called when classifier flags something (Flash)
#   - review:     called periodically for deeper reasoning (Pro)
#
# Each tier can have its own provider and model. If tier-specific keys aren't
# set, falls back to defaults defined in const.py.

def create_tier_provider(
    config: dict,
    tier: str,
) -> LLMProvider:
    """
    Build a provider for a specific observer tier.

    tier must be one of: 'classifier', 'reasoning', 'review', 'conversation'.
    Every provider has its own dedicated credential field (see
    const.PROVIDER_API_KEY_FIELDS) so a tier can use a different provider than
    the Main Agent without clobbering or losing either key.
    """
    from .const import (
        CONF_API_KEY, CONF_MODEL, PROVIDER_API_KEY_FIELDS,
        DEFAULT_CLASSIFIER_PROVIDER, DEFAULT_CLASSIFIER_MODEL,
        DEFAULT_REASONING_PROVIDER, DEFAULT_REASONING_MODEL,
        DEFAULT_REVIEW_PROVIDER, DEFAULT_REVIEW_MODEL,
    )

    main_provider = config.get("llm_provider", "groq")
    main_model = config.get(CONF_MODEL, "openai/gpt-oss-120b")
    tier_defaults = {
        "classifier":   (DEFAULT_CLASSIFIER_PROVIDER, DEFAULT_CLASSIFIER_MODEL),
        "reasoning":    (DEFAULT_REASONING_PROVIDER, DEFAULT_REASONING_MODEL),
        "review":       (DEFAULT_REVIEW_PROVIDER, DEFAULT_REVIEW_MODEL),
        "conversation": (
            main_provider,
            main_model,
        ),
    }

    if tier not in tier_defaults:
        raise ValueError(f"Unknown tier: {tier}")

    default_provider, default_model = tier_defaults[tier]

    provider_name = config.get(f"{tier}_provider")
    model = config.get(f"{tier}_model")
    if not provider_name:
        provider_name = main_provider if tier in ("classifier", "reasoning") else default_provider
    if not model:
        model = main_model if tier in ("classifier", "reasoning") and provider_name == main_provider else default_model

    # Each provider's own field; ollama needs none. Falls back to the shared
    # api_key for an unrecognised provider name rather than raising.
    key_field = PROVIDER_API_KEY_FIELDS.get(provider_name, CONF_API_KEY)
    api_key = config.get(key_field, "") if key_field else ""

    # Per-tier base_url wins; otherwise the shared llm_base_url applies for
    # local/self-hosted backends (Ollama on the GPU server, any OpenAI-compatible
    # endpoint). Cloud providers keep their canonical endpoints.
    base_url = config.get(f"{tier}_base_url")
    if not base_url and provider_name in ("ollama", "custom"):
        provider_url_key = {
            "custom": "custom_base_url",
            "ollama": "ollama_base_url",
        }[provider_name]
        base_url = config.get(provider_url_key) or config.get("llm_base_url") or None

    _LOGGER.debug("Creating %s tier provider: %s / %s", tier, provider_name, model)

    p = create_provider(
        provider_name=provider_name,
        api_key=api_key,
        model=model,
        base_url=base_url,
    )
    try:
        if p is not None:
            p.tier = tier   # best-effort: attribute this tier's token usage (Tranche 1)
    except Exception:  # a provider factory must never fail on a telemetry tag
        pass
    return p


def _classify_conn_error(exc) -> str:
    """Map a provider/client exception to a config-flow error key."""
    msg = str(exc).lower()
    if isinstance(exc, TimeoutError):
        return "cannot_connect"
    if any(t in msg for t in ("auth", "api key", "api_key", "401", "403",
                              "unauthorized", "invalid key", "permission")):
        return "invalid_auth"
    if any(t in msg for t in ("connect", "timeout", "timed out", "refused",
                              "resolve", "unreachable", "getaddrinfo",
                              "name or service", "connection", "network")):
        return "cannot_connect"
    return "unknown"


def _is_model_not_found(exc) -> bool:
    """Whether `exc` looks like a "model doesn't exist" response rather than a
    connection/auth failure. Every provider validates the key before checking
    the model, so this actually proves the key and endpoint are good — it
    just means the probe model (a fixed placeholder, since test_connection
    runs before the user picks a real model) isn't one this provider offers."""
    msg = str(exc).lower()
    if "model" not in msg:
        return False
    return any(t in msg for t in (
        "does not exist", "not found", "not_found", "no such model",
        "unknown model", "invalid model", "unsupported model",
    ))


async def test_connection(hass, provider, api_key, model, base_url):
    """Verify the LLM is reachable and the credentials work, so setup can fail
    fast on a bad URL or key instead of installing into a broken state. Returns
    None on success, else a config-flow error key ('cannot_connect' |
    'invalid_auth' | 'unknown'). Client construction (which does blocking SSL
    cert loading) and the ping both run in the executor; never raises.

    A local/self-hosted backend (Ollama) is validated for **reachability**, not
    for a specific model: the probe model is a fixed placeholder chosen before
    the user picks a real one, and a self-hosted server almost never has a cloud
    model id (e.g. the default ``openai/gpt-oss-120b``) pulled — a chat ping with
    it 404s "model not found" even though the endpoint is perfectly reachable
    (issue #383). So for Ollama we list the server's models instead, which proves
    it answers without needing any particular model pulled.
    """
    provider = (provider or "").strip().lower()

    def _ping():
        client = create_provider(provider, api_key, model, base_url or None)
        if client is None:
            raise RuntimeError("cannot_connect")
        if provider == "ollama":
            # Reachability probe via the OpenAI-compatible model list
            # (GET <base>/models). Model-independent, and far cheaper than a
            # generation that could trigger a cold model load.
            inner = getattr(client, "_client", None)
            lister = getattr(getattr(inner, "models", None), "list", None)
            if callable(lister):
                lister()
                return None
        return client.chat([{"role": "user", "content": "ping"}],
                           tools=None, max_tokens=5)
    try:
        await hass.async_add_executor_job(_ping)
        return None
    except Exception as exc:
        # A "model not found" response can only come from a server that received
        # and answered the request — exactly the reachability we validate — so it
        # counts as a successful connection for every provider (the real model is
        # chosen in a later step). Ollama was previously excluded here, which is
        # why a reachable server without the placeholder model pulled still failed
        # setup (issue #383); the reachability probe above now handles the common
        # path and this stays as a backstop for the chat fallback.
        if _is_model_not_found(exc):
            return None
        return _classify_conn_error(exc)
