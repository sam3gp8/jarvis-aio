"""M13 acceptance scenario — conversational turn with a mid-sentence correction,
reconstructable from the records the feature leaves (roadmap DoD).

The episode: JARVIS starts streaming an answer, the user cuts in before it
finishes, JARVIS stops speaking, and the user's correction is answered against
what JARVIS was mid-saying — not from cold. This drives the real feature
functions in sequence and reconstructs the whole episode from their records, the
way an M12 scenario is journal-reconstructable. (The formal certification class
lands at the final cert milestone; this proves the closed loop end to end.)
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def mods(load):
    rs = load("reply_streaming")
    tts = load("tts_helper")
    cc = load("continued_conversation")
    tts._ACTIVE_ANNOUNCEMENTS.clear()
    cc._INTERRUPTED.clear()
    return rs, tts, cc


async def test_mid_sentence_correction_is_reconstructable(mods):
    rs, tts, cc = mods
    hass = FakeHass()
    device = "sat.kitchen"
    speaker = "media_player.kitchen"
    journal = []   # the episode, reconstructed step by step

    # ── 1. JARVIS streams a first answer; TTS begins on the first chunk ───────
    bridge = rs.ReplyStreamBridge()
    streamed_to_ha = []

    class _ChatLog:
        async def async_add_delta_content_stream(self, agent_id, stream):
            async for d in stream:
                if "content" in d:
                    streamed_to_ha.append(d["content"])

    async def _first_answer():
        # the model streams the opening of a wrong-lamp answer, then we register
        # the announcement as if it were being spoken on the kitchen speaker
        for chunk in ["Setting the ", "living room lamp ", "to forty percent"]:
            bridge.on_delta(chunk)
        tts.register_announcement([speaker], "reply",
                                  "Setting the living room lamp to forty percent")
        return "Setting the living room lamp to forty percent"

    first = await rs.run_streamed(lambda: _first_answer(), bridge, _ChatLog(),
                                  "conversation.jarvis")
    assert bridge.spoke and streamed_to_ha == ["Setting the ", "living room lamp ",
                                               "to forty percent"]
    journal.append(("spoke_first", first))

    # ── 2. The user barges in mid-sentence; JARVIS stops speaking ─────────────
    assert tts.active_announcement([speaker]) is not None     # still "talking"
    correction = "no, the bedroom one"
    interrupted = await tts.stop_announcement(hass, [speaker], force=False)
    assert interrupted is not None                            # a casual reply yields
    assert ("media_player", "media_stop") in [(d, s) for d, s, _ in hass.service_calls]
    assert tts.active_announcement([speaker]) is None         # playback cut
    journal.append(("interrupted", interrupted["text"]))

    # ── 3. The correction carries the interrupted context forward ─────────────
    cc.note_interruption(device, interrupted["text"], interrupted["context"])
    carried = cc.consume_interruption(device)
    assert carried and carried["text"] == first               # reconstructable
    journal.append(("corrected", correction, carried["text"]))

    # ── 4. Reconstruct the whole episode from the records ─────────────────────
    assert [e[0] for e in journal] == ["spoke_first", "interrupted", "corrected"]
    # the correction is anchored to the exact answer it interrupted
    assert journal[1][1] == first
    assert journal[2][2] == first
    # single-shot: a later ambient turn does NOT re-see the interruption
    assert cc.consume_interruption(device) is None


async def test_grave_announcement_is_not_interruptible_by_casual_speech(mods):
    # Safety property the scenario must preserve: an emergency announcement is
    # NOT stopped by someone merely talking over it.
    rs, tts, cc = mods
    hass = FakeHass()
    tts.register_announcement(["media_player.hall"], "hazard",
                              "Smoke detected. Please leave the house.")
    interrupted = await tts.stop_announcement(hass, ["media_player.hall"],
                                              force=False)
    assert interrupted is None
    assert hass.service_calls == []
    assert tts.active_announcement(["media_player.hall"]) is not None
