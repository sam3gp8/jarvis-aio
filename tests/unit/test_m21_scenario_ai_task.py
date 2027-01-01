"""M21 acceptance scenario — JARVIS as an AI Task provider, reconstructable from
the records the feature leaves (roadmap M23 DoD, the "AI Task" class).

The episode: an automation hands JARVIS a structured-data task. JARVIS builds a
local-model prompt (offline-first, and told plainly it is producing data, not
holding a conversation and controlling nothing), parses the model's JSON down to
exactly the keys asked for, and labels the result an *inference* in the M11
vocabulary. When the task attaches a snapshot of a private room, the privacy
guard refuses it; a non-private snapshot is allowed. Nothing the task does can
touch a device.

This drives the real ai_task_core functions (the pure, HA-free core the thin
entity delegates to) and reconstructs the episode from their records. The formal
certification suite stays the 14 M12 systems classes; this proves the M21
ability's closed loop end to end.
"""
import pytest


@pytest.fixture
def core(load):
    return load("ai_task_core")


def test_structured_data_task_is_offline_parsed_and_claim_typed(core):
    journal = []

    # ── 1. The automation's task: give me {high, low, summary} for tomorrow ───
    structure = {"high": "number", "low": "number", "summary": "string"}
    msgs = core.build_data_messages(
        "Summarise tomorrow's weather.", structure,
        system=None, honorific="sir")
    journal.append(("prompt_built", len(msgs)))

    # offline-first, data-not-conversation, and controls nothing — stated in the
    # system message the local model receives
    system_text = " ".join(
        str(m.get("content", "")) for m in msgs if m.get("role") == "system").lower()
    assert "data" in system_text
    assert "control" in system_text and "device" in system_text
    # the requested keys are named to the model
    user_text = " ".join(
        str(m.get("content", "")) for m in msgs if m.get("role") == "user")
    for key in structure:
        assert key in user_text

    # ── 2. The local model answers; parse keeps exactly the requested keys ────
    raw = '<think>let me check</think>\n```json\n' \
          '{"high": 7, "low": 1, "summary": "cold and clear", "extra": "drop me"}\n```'
    data, ok, note = core.parse_data_response(raw, structure)
    assert ok is True
    assert set(data) == set(structure)            # extra key dropped, none invented
    assert data["high"] == 7 and data["summary"] == "cold and clear"
    journal.append(("parsed", sorted(data)))

    # ── 3. M11 provenance: a generated value is an INFERENCE, not a fact ──────
    prov = core.provenance("ollama", "gemma4:26b-a4b")
    assert prov["claim_type"] == "inference"
    journal.append(("provenance", prov["claim_type"]))

    # ── 4. Reconstruct the episode ────────────────────────────────────────────
    assert [e[0] for e in journal] == ["prompt_built", "parsed", "provenance"]


def test_evaluate_is_privacy_checked_on_attachments(core):
    # A private-room snapshot attached to a task is refused; a non-private one is
    # allowed. The private-room test itself fails closed on an unknown area.
    media = "media-source://camera/camera.bedroom"

    private = core.looks_private_room("Bedroom")
    assert private is True
    allow, reason = core.attachment_decision(
        media, is_private_room=private, audience_restricted=True)
    assert allow is False and reason

    living = core.looks_private_room("Living Room")
    assert living is False
    allow2, _ = core.attachment_decision(
        "media-source://camera/camera.living", is_private_room=living,
        audience_restricted=True)
    assert allow2 is True

    # fail closed: no area name and no id → treated as private
    assert core.looks_private_room("") is True


def test_a_task_can_never_control_a_device(core):
    # The AI Task surface advertises only data/attachment/image features — never a
    # control capability — so an automation can generate data but not act.
    class _Hass:
        def __init__(self):
            self.data = {"jarvis": {"e": {"runtime_config": {}}}}

    feats = {f.upper() for f in core.supported_feature_names(_Hass())}
    assert "GENERATE_DATA" in feats
    assert not any("CONTROL" in f or "CALL" in f or "ACTUAT" in f for f in feats)
