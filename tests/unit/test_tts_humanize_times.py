"""#789 — JARVIS speaks clock times the way a person says them.

Piper/espeak read "8:00 PM" as "eight zero zero P M" and "00:00" as
"zero zero zero zero". `tts_helper._humanize_times_en` rewrites clock times in
the final spoken text ("8 pm", "midnight", "noon") just before TTS, and
`humanize_spoken_text` applies it only for English speech so non-English voices
never get English words injected (#334 — 22 languages)."""
import types

import pytest


@pytest.fixture
def th(load):
    return load("tts_helper")


# ── pure English humanizer ───────────────────────────────────────────────────

@pytest.mark.parametrize("raw, spoken", [
    # on-the-hour 12h → drop the :00 that reads as "zero zero"
    ("Alarm at 8:00 PM.", "Alarm at 8 pm."),
    ("Alarm at 08:00 PM.", "Alarm at 8 pm."),
    ("at 8:00 am", "at 8 am"),
    # midnight / noon
    ("Set for 12:00 AM.", "Set for midnight."),
    ("Lunch at 12:00 PM.", "Lunch at noon."),
    ("00:00", "midnight"),
    # minutes kept, am/pm lower-cased (12h is always safe — it carries am/pm)
    ("Reminder 8:30 PM today", "Reminder 8:30 pm today"),
    ("9:05 am", "9:05 am"),
    # unambiguous 24h (leading zero or 13–23) → 12h phrasing, no double "am pm"
    ("Depart 20:00.", "Depart 8 pm."),
    ("Depart 20:30.", "Depart 8:30 pm."),
    ("Sunrise 06:00", "Sunrise 6 am"),
    ("13:15", "1:15 pm"),
    ("23:59", "11:59 pm"),
    # p.m. with dots — the trailing "." is kept on purpose (eating it would also
    # swallow a sentence-ending period and merge sentences for Piper).
    ("meet 7:00 p.m.", "meet 7 pm."),
])
def test_humanizes_english_clock_times(th, raw, spoken):
    assert th._humanize_times_en(raw) == spoken


@pytest.mark.parametrize("raw", [
    # bare ambiguous times (no am/pm, no leading zero, hour 1–12): could be a
    # timer, a score or a ratio — never rewritten, so "2:30 left on the timer"
    # is not turned into "2:30 pm".
    "2:30 left on the timer",
    "final score 3:1",
    "a 1:1 mix",
    "chapter 2:16",
    "8:30 remaining",
    "12:00 of footage",
    # no time at all
    "turn on the kitchen light",
    "",
])
def test_leaves_non_clock_and_ambiguous_text_untouched(th, raw):
    assert th._humanize_times_en(raw) == raw


def test_no_double_substitution_on_12h_with_minutes(th):
    # The 24h pass must not re-tag "8:30" inside the "8:30 pm" the 12h pass made.
    assert th._humanize_times_en("8:30 PM") == "8:30 pm"
    assert "am pm" not in th._humanize_times_en("8:30 PM")


def test_multiple_times_in_one_sentence(th):
    assert th._humanize_times_en(
        "Briefing: trash out by 7:00 AM, dinner at 6:30 PM, lights off 23:00."
    ) == "Briefing: trash out by 7 am, dinner at 6:30 pm, lights off 11 pm."


def test_malformed_12h_hour_left_as_is(th):
    # 13:00 PM is not a real 12h time — don't invent "1 pm" from it.
    assert th._humanize_times_en("13:00 PM") == "13:00 PM"


# ── language gating ──────────────────────────────────────────────────────────

def test_humanize_spoken_text_english_param_rewrites(th):
    assert th.humanize_spoken_text(
        None, "Alarm at 8:00 PM.", "tts.piper", language="en"
    ) == "Alarm at 8 pm."


@pytest.mark.parametrize("lang", ["de", "de-DE", "ru", "fr-FR"])
def test_humanize_spoken_text_non_english_is_untouched(th, lang):
    raw = "Wecker um 8:00 PM."
    assert th.humanize_spoken_text(None, raw, "tts.piper", language=lang) == raw


def test_spoken_language_falls_back_to_voice_name(th, monkeypatch):
    # language=None, but the resolved Piper voice name encodes the language.
    monkeypatch.setattr(
        th, "_resolve_voice_language",
        lambda hass, ent, rcs=None: ("de_DE-thorsten-high", None, True),
    )
    raw = "Wecker um 8:00 PM."
    assert th.humanize_spoken_text(None, raw, "tts.piper") == raw

    monkeypatch.setattr(
        th, "_resolve_voice_language",
        lambda hass, ent, rcs=None: ("en_GB-jarvis-high", None, True),
    )
    assert th.humanize_spoken_text(
        None, "Alarm at 8:00 PM.", "tts.piper"
    ) == "Alarm at 8 pm."


def test_unresolvable_language_defaults_to_english(th, monkeypatch):
    # No language param and no voice resolved → default install is English, so
    # the raw-time problem still gets fixed rather than left broken.
    monkeypatch.setattr(
        th, "_resolve_voice_language",
        lambda hass, ent, rcs=None: (None, None, False),
    )
    assert th.humanize_spoken_text(
        None, "Alarm at 8:00 PM.", "tts.piper"
    ) == "Alarm at 8 pm."


def test_resolver_error_defaults_to_english(th, monkeypatch):
    # A broken resolver must never propagate; with no language it falls back to
    # the English default (the common install) rather than leaving speech broken.
    def _boom(*a, **k):
        raise RuntimeError("resolver down")
    monkeypatch.setattr(th, "_resolve_voice_language", _boom)
    assert th.humanize_spoken_text(None, "x at 8:00 PM", "tts.piper") == "x at 8 pm"


def test_humanize_spoken_text_never_raises_on_empty(th):
    # Totality: falsy text is returned as-is, no exception.
    assert th.humanize_spoken_text(None, "", "tts.piper") == ""
    assert th.humanize_spoken_text(None, None, "tts.piper") is None
