"""M16 — interpreter mode (interpreter.py).

Two-language live interpreting with explicit start/stop and an inactivity
timeout. While active, each turn is translated into the other language. Off by
default. The translator seam is injected here (no model needed).
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def interp(load):
    mod = load("interpreter")
    mod.stop("test-reset")   # ensure no session leaks between tests
    yield mod
    mod.stop("test-reset")


def _hass(cfg=None):
    h = FakeHass()
    base = {"interpreter_enabled": True}
    if cfg:
        base.update(cfg)
    h.data["jarvis"] = {"e": {"runtime_config": base}}
    return h


async def _swap_translator(hass, text, name_a, name_b):
    # Deterministic stand-in: tag the text so tests can assert translation ran.
    return f"[{name_b}] {text}"


# ── enable switch (off by default) ──────────────────────────────────────────────

def test_disabled_by_default(interp):
    h = FakeHass()
    assert interp.interpreter_enabled(h) is False


def test_can_be_enabled(interp):
    assert interp.interpreter_enabled(_hass()) is True


# ── start / stop ────────────────────────────────────────────────────────────────

def test_start_sets_session(interp):
    res = interp.start(_hass(), "en", "es")
    assert res["success"] and res["lang_a"] == "en" and res["lang_b"] == "es"
    assert interp.active_session() is not None


def test_start_needs_two_languages(interp):
    assert interp.start(_hass(), "en", "")["success"] is False


def test_start_rejects_same_language(interp):
    assert interp.start(_hass(), "en", "EN")["success"] is False


def test_stop_clears_session(interp):
    interp.start(_hass(), "en", "es")
    res = interp.stop("command")
    assert res["stopped"] is True and interp.active_session() is None


def test_is_active_requires_enabled(interp):
    interp.start(_hass(), "en", "es")
    assert interp.is_active(_hass()) is True
    # Same session, feature turned off → not active.
    assert interp.is_active(FakeHass()) is False


# ── stop-command detection ───────────────────────────────────────────────────────

@pytest.mark.parametrize("t", [
    "stop interpreting", "stop the interpreter", "end translation",
    "interpreter off", "cancel interpreting",
])
def test_stop_command_detected(interp, t):
    assert interp.is_stop_command(t) is True


def test_non_stop_not_detected(interp):
    assert interp.is_stop_command("where is the bathroom") is False


# ── timeout ──────────────────────────────────────────────────────────────────────

def test_is_expired(interp):
    interp.start(_hass({"interpreter_timeout_s": 60}), "en", "es")
    sess = interp.active_session()
    base = sess["started_at"]
    assert interp.is_expired(base + 30) is False
    assert interp.is_expired(base + 61) is True


def test_touch_refreshes(interp):
    interp.start(_hass({"interpreter_timeout_s": 60}), "en", "es")
    base = interp.active_session()["started_at"]
    interp.touch(base + 50)
    assert interp.is_expired(base + 80) is False     # 80 - 50 = 30 < 60
    assert interp.is_expired(base + 120) is True      # 120 - 50 = 70 > 60


# ── per-turn handler ──────────────────────────────────────────────────────────────

async def test_handle_inactive_returns_none(interp):
    assert await interp.async_handle_turn(_hass(), "hola") is None


async def test_handle_translates(interp):
    h = _hass()
    interp.start(h, "en", "es")
    name_b = interp.active_session()["name_b"]          # display name, e.g. "Spanish"
    out = await interp.async_handle_turn(h, "hello there", translator=_swap_translator)
    assert out == f"[{name_b}] hello there"
    assert interp.active_session() is not None          # still running


async def test_handle_stop_command_ends(interp):
    h = _hass()
    interp.start(h, "en", "es")
    out = await interp.async_handle_turn(h, "stop interpreting", translator=_swap_translator)
    assert "off" in out.lower() and interp.active_session() is None


async def test_handle_timeout_ends(interp):
    h = _hass({"interpreter_timeout_s": 60})
    interp.start(h, "en", "es")
    base = interp.active_session()["started_at"]
    out = await interp.async_handle_turn(h, "hola", translator=_swap_translator,
                                         now=base + 120)
    assert "timed out" in out.lower() and interp.active_session() is None


async def test_handle_graceful_without_model(interp):
    # translator returns None (no model) → graceful note, session stays.
    async def _none(hass, text, a, b):
        return None
    h = _hass()
    interp.start(h, "en", "es")
    out = await interp.async_handle_turn(h, "hello", translator=_none)
    assert "can't translate" in out.lower() and interp.active_session() is not None
