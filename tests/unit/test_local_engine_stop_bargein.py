"""local_engine: "stop" / "musik stop" barge-in maps to pausing the active player.

#717: a stop command shouted over a playing speaker — "MUSIK STOP!", "music stop",
a bare "stop"/"stopp"/"halt", or the German forms — must halt whatever is playing.
These are noun-first / bare / German phrasings the original verb-first English media
pattern ("stop the music") didn't catch. They resolve to media_pause on the single
ACTIVE player; with nothing (or more than one thing) playing they fall through to
the agent rather than guessing.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def le(load):
    return load("local_engine")


@pytest.fixture(autouse=True)
def _no_confirm(le, monkeypatch):
    monkeypatch.setattr(le, "_needs_confirmation", lambda *a, **k: False)


def _active(h=None):
    h = h or FakeHass()
    h.states.set("media_player.lounge", "playing", friendly_name="Lounge")
    return h


@pytest.mark.parametrize("phrase", [
    "musik stop", "music stop", "music off", "stop", "stop it", "stop the music",
    "stop playing", "pause", "halt", "quiet", "stopp", "musik stopp", "musik aus",
    "sei still", "ruhe",
])
async def test_stop_pauses_active_player(le, phrase):
    h = _active()
    result = await le.try_local(h, phrase, "sir")
    assert result is not None and result.success, phrase
    assert ("media_player", "media_pause", {"entity_id": "media_player.lounge"}) in h.service_calls, phrase


async def test_bare_stop_no_player_falls_through(le):
    h = FakeHass()                               # nothing playing
    result = await le.try_local(h, "stop", "sir")
    assert result is None
    assert h.service_calls == []


async def test_stop_ambiguous_two_active_falls_through(le):
    h = FakeHass()
    h.states.set("media_player.a", "playing")
    h.states.set("media_player.b", "playing")    # two active → ambiguous
    result = await le.try_local(h, "stop", "sir")
    assert result is None
    assert h.service_calls == []


async def test_stop_the_laundry_not_hijacked(le):
    """A non-media "stop" must not be hijacked into pausing the speaker."""
    h = _active()
    result = await le.try_local(h, "stop the laundry", "sir")
    # Either no local match, or at least NOT a media_pause of the lounge speaker.
    assert ("media_player", "media_pause", {"entity_id": "media_player.lounge"}) not in h.service_calls
