"""Localized safety-notification templates."""
import pytest


@pytest.fixture
def i18n(load):
    return load("notify_i18n")


def test_english_freeze_matches_original_wording(i18n):
    msg = i18n.message("freeze_critical", "en", honorific="Sir",
                       reading="18.0°F", set_to="55°F")
    assert msg.startswith("Sir, outdoor temperature has dropped to 18.0°F")
    assert "55°F" in msg


def test_french_freeze_is_french_and_filled(i18n):
    msg = i18n.message("freeze_critical", "fr", honorific="Monsieur",
                       reading="-10,0°C", set_to="13°C")
    assert "température extérieure" in msg and "-10,0°C" in msg and "13°C" in msg


def test_region_suffix_normalized(i18n):
    assert "Außentemperatur" in i18n.message("freeze_warning", "de-DE",
                                             honorific="Sir", reading="2°C")


def test_unknown_language_falls_back_to_english(i18n):
    assert i18n.message("freeze_warning", "xx", honorific="Sir",
                        reading="2°C").startswith("Sir, outdoor temperature")


def test_unknown_key_is_safe(i18n):
    assert i18n.message("nope", "fr", honorific="X") == ""


def test_titles_localized_with_fallback(i18n):
    assert i18n.title("intrusion_confirmed", "fr") == "JARVIS — INTRUSION"
    assert i18n.title("lockdown", "de") == "JARVIS — Haus gesichert"
    assert i18n.title("lockdown", "xx") == "JARVIS — House Secured"   # fallback
    assert i18n.title("unknown_type", "fr") == "JARVIS"               # default


def test_intrusion_ctx_fragments(i18n):
    assert i18n.message("intrusion_ctx_open", "fr", name="Front Door") == " (Front Door ouvert)"
    assert i18n.message("intrusion_ctx_armed", "es") == " (alarma armada)"


def test_intrusion_sleep_body_localized(i18n):
    # #633: the night-watch (household asleep) push body was hardcoded English
    # even with output_language=it. Both variants now localize via notify_i18n.
    it_entry = i18n.message("intrusion_sleep_entry", "it",
                            honorific="Maurizio", where="il disimpegno")
    assert "possibile ingresso" in it_entry and "il disimpegno" in it_entry
    assert "Maurizio" in it_entry and "asleep" not in it_entry   # not mixed EN
    it_motion = i18n.message("intrusion_sleep_motion", "it",
                             honorific="Maurizio", where="il disimpegno")
    assert "movimento" in it_motion and "la casa dorme" in it_motion
    # English base keeps the original wording.
    assert i18n.message("intrusion_sleep_entry", "en", honorific="Sir",
                        where="the hallway") == (
        "Sir, a possible entry was detected at the hallway while the household "
        "is asleep. Investigating.")
    # Unknown language falls back to English, never a mixed-language body.
    assert i18n.message("intrusion_sleep_motion", "xx", honorific="Sir",
                        where="the hallway").startswith("Sir, motion detected at")


def test_russian_freeze_is_russian_and_filled(i18n):
    msg = i18n.message("freeze_critical", "ru", honorific="сэр",
                       reading="-18°C", set_to="13°C")
    assert "температура" in msg and "-18°C" in msg and "13°C" in msg


def test_russian_title_and_conjunction(i18n):
    assert i18n.title("intrusion_confirmed", "ru") == "JARVIS — ВТОРЖЕНИЕ"
    assert i18n.join_names(["A", "B"], "ru") == "A и B"


def test_ukrainian_and_polish_are_localized_and_filled(i18n):
    uk = i18n.message("freeze_warning", "uk", honorific="пане", reading="-5°C")
    assert "температура" in uk and "-5°C" in uk
    pl = i18n.message("freeze_warning", "pl", honorific="proszę pana", reading="-5°C")
    assert "temperatura" in pl and "-5°C" in pl
    assert i18n.title("intrusion_confirmed", "uk") == "JARVIS — ВТОРГНЕННЯ"
    assert i18n.title("intrusion_confirmed", "pl") == "JARVIS — WŁAMANIE"
    assert i18n.join_names(["A", "B"], "uk") == "A і B"
    assert i18n.join_names(["A", "B"], "pl") == "A i B"


def test_all_message_keys_cover_all_title_languages(i18n):
    # every message/title present in English must at least exist; the coverage
    # must be symmetric so nothing silently misses a language and falls back to
    # English mid-notification (the "mixed language" bug — discussion #55).
    langs = {"en", "fr", "de", "es", "it", "nl", "pt", "ru", "uk", "pl"}
    for key, table in i18n.MESSAGES.items():
        assert set(table.keys()) == langs, f"{key} missing languages"
    for key, table in i18n.TITLES.items():
        assert set(table.keys()) == langs, f"title {key} missing languages"


def test_placeholders_match_english_in_every_language(i18n):
    # A translated template with a different placeholder set than English would
    # raise KeyError at format() time (masked by the English fallback) or drop a
    # value. Enforce that every language's template carries the same {fields}.
    import re

    def phs(s):
        return set(re.findall(r"{(\w+)}", s))

    for key, table in i18n.MESSAGES.items():
        expected = phs(table["en"])
        for lang, tmpl in table.items():
            assert phs(tmpl) == expected, f"{key}/{lang} placeholder mismatch"
