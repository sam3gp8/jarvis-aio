"""Fast-chat tier routing (latency work): a small/fast model answers simple
conversational turns, the big Main Agent model handles complex ones — split by
the complexity score local_engine already computes.

These exercise the pure policy (``fast_chat.fast_tier_target`` /
``fast_model_name``); the conversation wiring just swaps the provider/model this
returns into the ``run_agent`` call.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def fc(load):
    return load("fast_chat")


def _cfg(**over):
    base = {
        "fast_chat_enabled": True,
        "fast_model": "gemma3n:e4b",
        "fast_provider": "",
        "fast_chat_max_complexity": 70,
        "llm_provider": "ollama",
    }
    base.update(over)
    return base


# ── the route: a simple conversational turn goes to the small model ──────────

def test_simple_turn_routes_to_fast_model(fc):
    t = fc.fast_tier_target(_cfg(), 40)
    assert t == {"provider": "ollama", "model": "gemma3n:e4b"}


def test_complex_turn_stays_on_main_agent(fc):
    assert fc.fast_tier_target(_cfg(), 85) is None          # >= threshold → big model


def test_threshold_is_exclusive_at_boundary(fc):
    assert fc.fast_tier_target(_cfg(), 70) is None           # exactly at threshold → big
    assert fc.fast_tier_target(_cfg(), 69) is not None       # just below → fast


def test_custom_threshold_respected(fc):
    assert fc.fast_tier_target(_cfg(fast_chat_max_complexity=50), 60) is None
    assert fc.fast_tier_target(_cfg(fast_chat_max_complexity=50), 40) is not None


# ── direct-reasoning sentinel and odd complexity values never divert ─────────

def test_direct_reasoning_sentinel_uses_big_model(fc):
    # complexity == -1 means "skip local triage, go straight to the reasoning
    # agent" — must never be stolen by the fast tier.
    assert fc.fast_tier_target(_cfg(), -1) is None


def test_nonint_complexity_is_safe(fc):
    assert fc.fast_tier_target(_cfg(), None) is None
    assert fc.fast_tier_target(_cfg(), "nope") is None


def test_bad_threshold_falls_back_to_default(fc):
    # garbage threshold → default 70, so complexity 40 still routes to fast
    assert fc.fast_tier_target(_cfg(fast_chat_max_complexity="x"), 40) is not None
    assert fc.fast_tier_target(_cfg(fast_chat_max_complexity="x"), 75) is None


# ── enable gate and model presence ───────────────────────────────────────────

def test_disabled_never_routes(fc):
    assert fc.fast_tier_target(_cfg(fast_chat_enabled=False), 10) is None


def test_enabled_as_truthy_string(fc):
    assert fc.fast_tier_target(_cfg(fast_chat_enabled="true"), 10) is not None
    assert fc.fast_tier_target(_cfg(fast_chat_enabled="off"), 10) is None


def test_blank_model_never_routes(fc):
    assert fc.fast_tier_target(_cfg(fast_model=""), 10) is None
    assert fc.fast_tier_target(_cfg(fast_model="   "), 10) is None


def test_non_dict_config_is_safe(fc):
    assert fc.fast_tier_target(None, 10) is None
    assert fc.fast_tier_target("x", 10) is None


# ── provider resolution ──────────────────────────────────────────────────────

def test_blank_fast_provider_falls_back_to_main(fc):
    t = fc.fast_tier_target(_cfg(fast_provider="", llm_provider="ollama"), 10)
    assert t["provider"] == "ollama"


def test_explicit_fast_provider_wins(fc):
    t = fc.fast_tier_target(_cfg(fast_provider="custom"), 10)
    assert t["provider"] == "custom"


def test_provider_defaults_to_ollama_when_unset(fc):
    t = fc.fast_tier_target(_cfg(fast_provider="", llm_provider=""), 10)
    assert t["provider"] == "ollama"


# ── fast_model_name (keep-warm helper) ───────────────────────────────────────

def test_fast_model_name_when_enabled(fc):
    assert fc.fast_model_name(_cfg()) == "gemma3n:e4b"


def test_fast_model_name_none_when_disabled(fc):
    assert fc.fast_model_name(_cfg(fast_chat_enabled=False)) is None


def test_fast_model_name_none_when_blank(fc):
    assert fc.fast_model_name(_cfg(fast_model="")) is None


# ── fast_chat_status (panel discoverability, #726) ───────────────────────────

def test_status_active_when_enabled_with_model(fc):
    s = fc.fast_chat_status(_cfg())
    assert s["state"] == "active"
    assert s["enabled"] is True and s["model"] == "gemma3n:e4b"
    assert s["provider"] == "ollama" and s["threshold"] == 70
    assert "below 70" in s["reason"]


def test_status_inactive_when_disabled(fc):
    s = fc.fast_chat_status(_cfg(fast_chat_enabled=False))
    assert s["state"] == "inactive"
    assert "off" in s["reason"].lower()


def test_status_inactive_when_enabled_but_no_model(fc):
    s = fc.fast_chat_status(_cfg(fast_model=""))
    assert s["state"] == "inactive"
    assert "no fast model" in s["reason"].lower()


def test_status_bypassed_when_direct_reasoning_on(fc):
    # enabled + model set, but direct-reasoning forces every turn to the big model
    s = fc.fast_chat_status(_cfg(direct_reasoning=True))
    assert s["state"] == "configured"
    assert "direct-reasoning" in s["reason"].lower()


def test_status_resolves_explicit_fast_provider(fc):
    s = fc.fast_chat_status(_cfg(fast_provider="groq"))
    assert s["provider"] == "groq" and s["fast_provider_explicit"] is True


def test_status_threshold_junk_falls_back_to_default(fc):
    s = fc.fast_chat_status(_cfg(fast_chat_max_complexity="not-a-number"))
    assert s["threshold"] == 70


# ── fast_chat_routing_preview (acceptance criteria, #726) ────────────────────

def test_preview_below_threshold_routes_fast_at_or_above_stays_main(fc):
    rows = fc.fast_chat_routing_preview(_cfg())
    lanes = {r["complexity"]: r["lane"] for r in rows}
    assert lanes[10] == "fast" and lanes[40] == "fast" and lanes[69] == "fast"
    assert lanes[70] == "main" and lanes[85] == "main"


def test_preview_direct_reasoning_sentinel_bypasses_fast(fc):
    rows = fc.fast_chat_routing_preview(_cfg())
    sentinel = [r for r in rows if r["complexity"] == -1]
    assert sentinel and sentinel[0]["lane"] == "main"
    assert sentinel[0].get("label") == "direct-reasoning"


def test_preview_all_main_when_tier_inactive(fc):
    rows = fc.fast_chat_routing_preview(_cfg(fast_chat_enabled=False))
    assert all(r["lane"] == "main" for r in rows)
