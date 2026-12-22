"""M14 — visual output surfaces (display.py / show_on_screen).

Covers the roadmap acceptance tests: a camera plays on a named screen; a
restricted viewer can't get a private-room camera / another person's agenda on a
shared screen; unknown/offline screens fail clearly; one request drives exactly
one surface; and the feature is off by default.
"""
import types

import pytest

from fakes import FakeHass


@pytest.fixture
def mods(load):
    display = load("display")
    audio_routing = load("audio_routing")
    presence = load("presence")
    privacy_guard = load("privacy_guard")
    actuation = load("actuation")
    priv = load("kernel.privacy")
    return types.SimpleNamespace(
        d=display, ar=audio_routing, presence=presence, pg=privacy_guard,
        actuation=actuation, priv=priv)


def _patch_rooms(mods, monkeypatch, *, areas=None, speakers=None, cam_area=None,
                 device_area="", people=None):
    """Stub the registry-/presence-backed helpers display.py leans on."""
    monkeypatch.setattr(mods.ar, "entity_area",
                        lambda hass, eid: (cam_area or "") if str(eid).startswith("camera.")
                        else (areas or {}).get(eid, ""))
    known = set((speakers or {}).keys()) | set((areas or {}).values())

    def _room_to_area(hass, room):
        norm = (room or "").strip().lower().replace(" ", "_")
        return norm if norm and norm in known else None

    monkeypatch.setattr(mods.ar, "_area_id_for_room", _room_to_area)
    monkeypatch.setattr(mods.ar, "speakers_in_area",
                        lambda hass, area: list((speakers or {}).get(area, [])))
    monkeypatch.setattr(mods.d, "_device_area", lambda hass, dev: device_area)
    monkeypatch.setattr(mods.presence, "per_person_locations",
                        lambda hass, summary=None: {"people": list(people or [])})


def _capture_actuation(mods, monkeypatch):
    calls = []

    async def _fake_exec(hass, **kw):
        calls.append(kw)
        return True, ""

    monkeypatch.setattr(mods.actuation, "execute_actuator", _fake_exec)
    monkeypatch.setattr(mods.actuation, "request", lambda *a, **k: object())
    return calls


def _tv_hass():
    h = FakeHass()
    h.states.set("media_player.living_room_tv", "on", friendly_name="Living Room TV")
    h.states.set("camera.front_door", "idle", friendly_name="Front Door")
    return h


# ── content classification ────────────────────────────────────────────────────
def test_classify_private_camera_is_sensitive(mods, monkeypatch):
    _patch_rooms(mods, monkeypatch, cam_area="master_bedroom")
    subj, cls = mods.d.classify_content(FakeHass(), "camera",
                                        target="camera.bedroom", config={})
    assert cls == mods.priv.SENSITIVE


def test_classify_public_camera_is_household(mods, monkeypatch):
    _patch_rooms(mods, monkeypatch, cam_area="front_porch")
    subj, cls = mods.d.classify_content(FakeHass(), "camera",
                                        target="camera.front_door", config={})
    assert cls == mods.priv.HOUSEHOLD


def test_classify_agenda_is_personal_to_person(mods, monkeypatch):
    subj, cls = mods.d.classify_content(FakeHass(), "agenda", person="Dana")
    assert cls == mods.priv.PERSONAL and subj == "dana"


def test_classify_weather_is_household(mods, monkeypatch):
    _, cls = mods.d.classify_content(FakeHass(), "weather")
    assert cls == mods.priv.HOUSEHOLD


# ── can_show: display's privacy orchestration over the M3 gate ────────────────
def test_can_show_household_always(mods, monkeypatch):
    # HOUSEHOLD never calls the per-viewer gate.
    monkeypatch.setattr(mods.pg, "can_disclose",
                        lambda *a, **k: pytest.fail("should not gate HOUSEHOLD"))
    assert mods.d.can_show(FakeHass(), subject="", classification=mods.priv.HOUSEHOLD,
                           audience=[], requester="sam")


def test_can_show_personal_unknown_audience_denies(mods):
    # PERSONAL content with no identifiable viewer is fail-closed.
    assert not mods.d.can_show(FakeHass(), subject="dana",
                               classification=mods.priv.PERSONAL,
                               audience=[], requester=None)


def test_can_show_personal_blocked_by_bystander(mods, monkeypatch):
    # A bystander who may NOT see dana's data blocks the whole screen.
    monkeypatch.setattr(mods.pg, "can_disclose",
                        lambda hass, **k: k.get("audience") == "dana")
    assert not mods.d.can_show(FakeHass(), subject="dana",
                               classification=mods.priv.PERSONAL,
                               audience=["dana", "guest"], requester="dana")


def test_can_show_personal_allowed_when_all_pass(mods, monkeypatch):
    monkeypatch.setattr(mods.pg, "can_disclose", lambda hass, **k: True)
    assert mods.d.can_show(FakeHass(), subject="dana",
                           classification=mods.priv.PERSONAL,
                           audience=["dana"], requester="dana")


# ── acceptance: show the front door on the living room TV ─────────────────────
async def test_show_camera_on_named_tv_plays_stream(mods, monkeypatch):
    h = _tv_hass()
    _patch_rooms(mods, monkeypatch,
                 speakers={"living_room": ["media_player.living_room_tv"]},
                 cam_area="front_porch")
    calls = _capture_actuation(mods, monkeypatch)

    res = await mods.d.show(h, content="camera", target="camera.front_door",
                            screen="living room", requester="sam",
                            config={"visual_output": True})
    assert res.get("success"), res
    assert len(calls) == 1                                  # ONE surface
    c = calls[0]
    assert c["domain"] == "media_player" and c["service"] == "play_media"
    assert c["data"]["media_content_id"] == "media-source://camera/camera.front_door"


# ── acceptance: privacy blocks a private-room camera on a shared screen ───────
async def test_private_camera_blocked_on_shared_screen(mods, monkeypatch):
    h = _tv_hass()
    # A bedroom camera (SENSITIVE) onto a living-room TV where a guest is present.
    _patch_rooms(mods, monkeypatch,
                 speakers={"living_room": ["media_player.living_room_tv"]},
                 cam_area="master_bedroom",
                 people=[{"name": "guest", "room": "living_room"}])
    calls = _capture_actuation(mods, monkeypatch)
    # Even if can_disclose were asked, deny for the guest.
    monkeypatch.setattr(mods.pg, "can_disclose", lambda hass, **k: False)

    res = await mods.d.show(h, content="camera", target="camera.bedroom",
                            screen="living room", requester="sam",
                            config={"visual_output": True})
    assert res.get("privacy_blocked") is True
    assert calls == []                                      # nothing actuated


async def test_other_persons_agenda_blocked_on_shared_screen(mods, monkeypatch):
    h = _tv_hass()
    _patch_rooms(mods, monkeypatch,
                 speakers={"living_room": ["media_player.living_room_tv"]},
                 people=[{"name": "guest", "room": "living_room"}])
    calls = _capture_actuation(mods, monkeypatch)
    monkeypatch.setattr(mods.pg, "can_disclose",
                        lambda hass, **k: k.get("audience") == "dana")

    res = await mods.d.show(h, content="agenda", person="Dana",
                            screen="living room", requester="dana",
                            config={"visual_output": True})
    assert res.get("privacy_blocked") is True
    assert calls == []


# ── acceptance: unknown / offline screen fails clearly ────────────────────────
async def test_unknown_screen_fails_clearly(mods, monkeypatch):
    h = _tv_hass()
    _patch_rooms(mods, monkeypatch)              # no speakers anywhere
    calls = _capture_actuation(mods, monkeypatch)

    res = await mods.d.show(h, content="weather", screen="observatory",
                            requester="sam", config={"visual_output": True})
    assert "error" in res and "observatory" in res["error"]
    assert calls == []


# ── acceptance: one request → one surface (dashboard via panel event) ─────────
async def test_dashboard_to_panel_fires_one_event(mods, monkeypatch):
    h = _tv_hass()
    _patch_rooms(mods, monkeypatch,
                 areas={}, speakers={}, device_area="kitchen")
    calls = _capture_actuation(mods, monkeypatch)

    res = await mods.d.show(h, content="energy", screen="here",
                            requesting_device="dev-kitchen", requester="sam",
                            config={"visual_output": True})
    assert res.get("success") and res["backend"] == "panel"
    assert calls == []                                      # no HA service call
    fired = [e for e in h.bus.fired if e[0] == "jarvis_show_on_screen"]
    assert len(fired) == 1 and fired[0][1]["content"] == "energy"


# ── scenario: voice → screen output, privacy-checked, journal-reconstructable ──
async def test_scenario_camera_on_tv_is_journal_reconstructable(mods, monkeypatch):
    # The full DoD scenario end to end on the REAL actuator seam: resolve →
    # privacy pass (public camera, no sensitive subject) → single surface → the
    # media service fires AND a canonical actuation event is published (the
    # ledger records it), so the episode can be reconstructed from the journal.
    h = _tv_hass()
    _patch_rooms(mods, monkeypatch,
                 speakers={"living_room": ["media_player.living_room_tv"]},
                 cam_area="front_porch")
    emitted = []
    monkeypatch.setattr(mods.actuation, "emit_event",
                        lambda hass, cap, eid, **kw: emitted.append((cap, eid, kw)))

    res = await mods.d.show(h, content="camera", target="camera.front_door",
                            screen="living room", requester="sam",
                            config={"visual_output": True})

    assert res.get("success") and res["backend"] == "media_player"
    assert ("media_player", "play_media") in [(d, s) for d, s, _ in h.service_calls]
    # journal-reconstructable: the canonical actuation event was published once
    assert len(emitted) == 1 and emitted[0][0] == "media_player.play_media"
    assert emitted[0][2].get("area") == "living_room"


# ── gate: off by default ───────────────────────────────────────────────────────
async def test_disabled_by_default(mods, monkeypatch):
    h = _tv_hass()
    _patch_rooms(mods, monkeypatch,
                 speakers={"living_room": ["media_player.living_room_tv"]})
    calls = _capture_actuation(mods, monkeypatch)

    res = await mods.d.show(h, content="camera", target="camera.front_door",
                            screen="living room", requester="sam", config={})
    assert "error" in res and "off" in res["error"].lower()
    assert calls == [] and h.bus.fired == []
