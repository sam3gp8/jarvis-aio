"""local_engine: a command naming a button.* entity defers to press_button (#709).

button entities are momentary one-shot actuators that only the agent's
press_button tool can fire. The local fast-path has no press capability, and its
media patterns are END-anchored — `re.search("mute$", …)` matches the trailing
"mute" of `button.philips_tv_mute`, so the fast-path used to route the command
to media_player.volume_mute and reply with a nonsense "muted" confirmation on a
device the user never meant. try_local now detects an explicit button.* id and
returns None so the command escalates to the LLM / press_button.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def le(load):
    return load("local_engine")


@pytest.fixture(autouse=True)
def _no_confirm(le, monkeypatch):
    monkeypatch.setattr(le, "_needs_confirmation", lambda *a, **k: False)


async def test_mute_button_id_does_not_hijack_media_player(le):
    # The bug: "...tv_mute" matched the end-anchored mute pattern and muted a
    # sole media_player. It must now defer instead.
    h = FakeHass()
    h.states.set("media_player.lounge", "playing", friendly_name="Lounge")
    h.states.set("button.philips_tv_mute", "unknown", friendly_name="TV Mute")
    result = await le.try_local(h, "drück button.philips_tv_mute", "sir")
    assert result is None                 # escalate to press_button
    assert h.service_calls == []          # nothing actuated locally


async def test_button_id_mid_sentence_defers(le):
    h = FakeHass()
    h.states.set("button.philips_sascha_ambilight", "unknown")
    result = await le.try_local(h, "press button.philips_sascha_ambilight now", "sir")
    assert result is None
    assert h.service_calls == []


async def test_button_id_defers_even_in_force_mode(le):
    h = FakeHass()
    h.states.set("media_player.lounge", "playing")
    h.states.set("button.reset_filter", "unknown")
    result = await le.try_local(h, "button.reset_filter", "sir", force=True)
    assert result is None
    assert h.service_calls == []


async def test_plain_mute_still_handled_locally(le):
    # No button id → the ordinary media fast-path must still mute the player.
    h = FakeHass()
    h.states.set("media_player.lounge", "playing", friendly_name="Lounge")
    result = await le.try_local(h, "mute the tv", "sir")
    assert result is not None and result.success
    assert ("media_player", "volume_mute",
            {"entity_id": "media_player.lounge", "is_volume_muted": True}) in h.service_calls
