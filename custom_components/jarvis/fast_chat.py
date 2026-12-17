"""Fast-chat tier — a small local model for simple conversational turns.

JARVIS's regex ``local_engine`` already handles ~95% of requests at zero API
cost and escalates only what it can't template. Historically every escalation
went to the single big Main Agent model, so a throwaway "tell me a joke" paid
the same cost as "analyse my energy use and draft a plan".

This tier splits that escalation in two, using the complexity score
``local_engine`` already computes:

  * a turn that escalates but scores **below** the threshold is conversational
    but un-templatable → send it to a small, fast model (e.g. Gemma 3n e4b);
  * anything at or above the threshold is genuinely complex → the big Main
    Agent model (e.g. Qwen3) handles it, exactly as before.

So the fast model carries everyday chat (instant), and the big model is reserved
for when depth actually matters. Pure routing policy — no I/O, no HA import — so
it is trivially testable; ``conversation.py`` consults it at the escalation point
and swaps the provider/model it hands to ``run_agent``.

Off until a fast model is named. Threshold and provider are configurable; a
blank fast provider means "same provider as the Main Agent" (the common case:
both are local Ollama models, differing only by tag).
"""
from __future__ import annotations

from .const import DEFAULT_FAST_CHAT_ENABLED, DEFAULT_FAST_MAX_COMPLEXITY


def _as_bool(v, default: bool = False) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def fast_tier_target(config: dict, complexity):
    """Return ``{"provider": ..., "model": ...}`` for the fast conversational
    tier when this turn should use the small model, else ``None`` (use the Main
    Agent unchanged).

    A turn routes to the fast tier only when ALL hold:
      * the tier is enabled (``fast_chat_enabled``);
      * a fast model is configured (``fast_model`` non-blank);
      * ``complexity`` is a real, non-negative score **below** the threshold
        (``fast_chat_max_complexity``, default 70).

    The non-negative guard matters: direct-reasoning mode passes ``complexity =
    -1`` to force the big reasoning agent, and that must never divert to the
    small model. A blank ``fast_provider`` falls back to the Main Agent's
    provider (``llm_provider``), since the usual setup is one Ollama server
    serving both the big and small models."""
    if not isinstance(config, dict):
        return None
    if not _as_bool(config.get("fast_chat_enabled"), DEFAULT_FAST_CHAT_ENABLED):
        return None
    model = str(config.get("fast_model") or "").strip()
    if not model:
        return None
    try:
        complexity = int(complexity)
    except (TypeError, ValueError):
        return None
    if complexity < 0:                       # direct-reasoning sentinel → big model
        return None
    try:
        thresh = int(config.get("fast_chat_max_complexity") or DEFAULT_FAST_MAX_COMPLEXITY)
    except (TypeError, ValueError):
        thresh = DEFAULT_FAST_MAX_COMPLEXITY
    if complexity >= thresh:
        return None
    provider = (str(config.get("fast_provider") or "").strip()
                or str(config.get("llm_provider") or "").strip()
                or "ollama")
    return {"provider": provider, "model": model}


def fast_model_name(config: dict):
    """The configured fast model, or ``None`` — for the keep-warm pinger, which
    warms it alongside the Main Agent model whenever the tier is enabled. Honours
    the same enable gate so a stale model name left in config isn't warmed."""
    if not isinstance(config, dict):
        return None
    if not _as_bool(config.get("fast_chat_enabled"), DEFAULT_FAST_CHAT_ENABLED):
        return None
    model = str(config.get("fast_model") or "").strip()
    return model or None


def resolve_fast_provider(config: dict) -> str:
    """The provider the fast tier would use: an explicit ``fast_provider``, else
    the Main Agent's ``llm_provider``, else ``ollama`` — the same precedence
    :func:`fast_tier_target` applies."""
    cfg = config if isinstance(config, dict) else {}
    return (str(cfg.get("fast_provider") or "").strip()
            or str(cfg.get("llm_provider") or "").strip()
            or "ollama")


def fast_chat_status(config: dict) -> dict:
    """A read-only summary of whether the fast-chat tier will actually route a
    low-complexity turn, and — when it won't — *why*. No I/O, so it's safe to
    compute on every panel read and trivially testable (#726).

    ``state`` is one of:
      * ``"active"``   — enabled, a fast model is set, and direct-reasoning is
        off, so turns scoring below the threshold take the fast lane;
      * ``"configured"`` — enabled with a model, but direct-reasoning mode is on,
        so every turn is forced to the Main Agent and the fast lane is bypassed;
      * ``"inactive"`` — the tier won't route anything (disabled, or no model).

    ``reason`` is a one-line, user-facing explanation suitable for the panel."""
    cfg = config if isinstance(config, dict) else {}
    enabled = _as_bool(cfg.get("fast_chat_enabled"), DEFAULT_FAST_CHAT_ENABLED)
    model = str(cfg.get("fast_model") or "").strip()
    provider = resolve_fast_provider(cfg)
    try:
        threshold = int(cfg.get("fast_chat_max_complexity") or DEFAULT_FAST_MAX_COMPLEXITY)
    except (TypeError, ValueError):
        threshold = DEFAULT_FAST_MAX_COMPLEXITY
    direct = _as_bool(cfg.get("direct_reasoning"), False)

    if not enabled:
        state = "inactive"
        reason = ("Fast Chat is off — every escalated turn goes to the Main "
                  "Agent. Turn on \u201cFast chat (simple turns)\u201d and pick a "
                  "fast model to use it.")
    elif not model:
        state = "inactive"
        reason = ("Fast Chat is on but no fast model is set, so it routes "
                  "nothing — turns still go to the Main Agent. Choose a Fast "
                  "Chat model above.")
    elif direct:
        state = "configured"
        reason = ("Direct-reasoning mode is on, so every turn is forced to the "
                  "Main Agent and Fast Chat is bypassed. Turn off direct "
                  "reasoning for the fast lane to take effect.")
    else:
        state = "active"
        reason = (f"Turns scoring below {threshold} route to the fast model "
                  f"({provider} / {model}); {threshold} and above stay on the "
                  f"Main Agent.")

    return {
        "enabled": enabled,
        "model": model,
        "provider": provider,
        "fast_provider_explicit": bool(str(cfg.get("fast_provider") or "").strip()),
        "threshold": threshold,
        "direct_reasoning": direct,
        "state": state,
        "reason": reason,
    }


# Representative complexity scores for the panel's routing preview. Synthetic
# numbers only — the preview never sends user conversation content anywhere.
_PREVIEW_SCORES = (10, 40, 69, 70, 85)


def fast_chat_routing_preview(config: dict, scores=_PREVIEW_SCORES) -> list:
    """For a handful of representative complexity scores, show which lane each
    would take — exactly as :func:`fast_tier_target` decides at runtime (#726).

    Uses synthetic scores only; no user text is scored or transmitted. Always
    appends the direct-reasoning sentinel (``complexity = -1``) to demonstrate
    that direct-reasoning turns bypass the fast lane entirely."""
    rows = []
    for s in scores:
        tier = fast_tier_target(config, s)
        rows.append({"complexity": int(s), "lane": "fast" if tier else "main"})
    sentinel = fast_tier_target(config, -1)
    rows.append({"complexity": -1, "label": "direct-reasoning",
                 "lane": "fast" if sentinel else "main"})
    return rows
