"""Tests for best-effort LLM resident recognition (#140 Phase 3).

The guard that matters most is covered in test_recognition_faces.py
(resident_present never reads the guess cache). Here we pin the matcher's own
behaviour: parsing, the opt-in gate, reference requirement, and that a match is
recorded only as a low-confidence guess."""
import base64
import io
import json
import os
import time

import pytest
from PIL import Image


def _jpeg(color=(200, 60, 60), size=(320, 240)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="JPEG", quality=95)
    return out.getvalue()


def _sent_images(messages):
    """The images in the prompt, opened."""
    return [Image.open(io.BytesIO(base64.b64decode(
                part["image_url"]["url"].split(",", 1)[1]))).convert("RGB")
            for part in messages[-1]["content"] if part["type"] == "image_url"]


class _Eyes:
    """A vision model that records what it was shown."""
    def __init__(self, text='{"name": "Sam", "confidence": 80}'):
        self._text = text
        self.images, self.text = [], ""

    def chat(self, *, messages, **kwargs):
        self.images = _sent_images(messages)
        self.text = " ".join(p["text"] for p in messages[-1]["content"]
                             if p["type"] == "text")
        return {"text": self._text}


FRAME = base64.b64encode(_jpeg((10, 10, 10))).decode()


@pytest.fixture
def mods(load, tmp_path, monkeypatch):
    fr = load("face_roster")
    monkeypatch.setattr(fr, "ROSTER_PATH", str(tmp_path / "face_roster.json"))
    fr._loaded = False
    fr._roster = {}

    rec = load("recognition")
    monkeypatch.setattr(rec, "FACE_REF_DIR", str(tmp_path / "faces_ref"))
    monkeypatch.setattr(rec, "FACE_SNAP_DIR", str(tmp_path / "faces_snap"))
    monkeypatch.setattr(rec, "CALIBRATION_PATH", str(tmp_path / "cal.json"))
    rec._CALIBRATION = {}
    rec._calibration_loaded = False
    rec._LLM_GUESS_CACHE.clear()

    gr = load("guest_roster")
    monkeypatch.setattr(gr, "ROSTER_PATH", str(tmp_path / "guest_roster.json"))
    gr._loaded = False
    gr._roster = {}

    jc = load("jarvis_config")
    llm = load("llm_recognition")
    return type("M", (), {"fr": fr, "gr": gr, "rec": rec, "jc": jc, "llm": llm})


class _FakeClient:
    def __init__(self, text):
        self._text = text
        self.called = False

    def chat(self, **kwargs):
        self.called = True
        return {"text": self._text}


# ── _parse_result ───────────────────────────────────────────────────────────────

def test_parse_result_matches_enrolled_resident(mods):
    allowed = {"sam": "Sam", "lee": "Lee"}
    out = mods.llm._parse_result('{"name": "Sam", "confidence": 88}', allowed)
    assert out == {"name": "Sam", "confidence": 88.0}


def test_parse_result_unknown_is_none(mods):
    assert mods.llm._parse_result('{"name": "unknown", "confidence": 0}', {"sam": "Sam"}) is None


def test_parse_result_non_resident_name_is_none(mods):
    # The model naming someone who isn't an enrolled resident is rejected.
    assert mods.llm._parse_result('{"name": "Burglar", "confidence": 95}', {"sam": "Sam"}) is None


def test_parse_result_clamps_confidence_and_tolerates_fences(mods):
    out = mods.llm._parse_result('```json\n{"name":"Sam","confidence":250}\n```', {"sam": "Sam"})
    assert out["name"] == "Sam" and out["confidence"] == 100.0


def test_parse_result_garbage_is_none(mods):
    assert mods.llm._parse_result("not json at all", {"sam": "Sam"}) is None


# ── _match_sync (references + a fake vision client) ─────────────────────────────

def test_match_sync_identifies_resident_with_reference(mods):
    mods.fr.add_resident("Sam")
    assert mods.rec.set_face_reference("Sam", _jpeg()) is True
    client = _FakeClient('{"name": "Sam", "confidence": 77}')
    out = mods.llm._match_sync(client, "vision-model", FRAME)
    assert client.called is True
    assert out == {"name": "Sam", "confidence": 77.0}


def test_match_sync_no_reference_skips_call(mods):
    # Resident exists but has no enrolled reference → no LLM call, no match.
    mods.fr.add_resident("Sam")
    client = _FakeClient('{"name": "Sam", "confidence": 99}')
    out = mods.llm._match_sync(client, "vision-model", FRAME)
    assert out is None
    assert client.called is False


def test_match_sync_no_residents_skips_call(mods):
    client = _FakeClient('{"name": "Sam", "confidence": 99}')
    assert mods.llm._match_sync(client, "vision-model", FRAME) is None
    assert client.called is False


# ── identify gate + identify_and_store ──────────────────────────────────────────

async def test_identify_disabled_returns_none(mods, fake_hass, monkeypatch):
    # Opt-in: with the flag off, identify never touches the model.
    monkeypatch.setattr(mods.jc, "get", lambda k, d=None: False)
    assert await mods.llm.identify(fake_hass, FRAME, "camera.front") is None


async def test_identify_and_store_records_low_conf_guess(mods, fake_hass, monkeypatch):
    monkeypatch.setattr(mods.llm, "_enabled", lambda: True)
    async def _fake_identify(hass, image_b64, camera_entity):
        return {"name": "Sam", "confidence": 72.0}
    monkeypatch.setattr(mods.llm, "identify", _fake_identify)

    out = await mods.llm.identify_and_store(fake_hass, FRAME, "camera.front_door")
    assert out == {"name": "Sam", "confidence": 72.0}
    # Recorded only in the separate guess cache (never the trusted one).
    guess = mods.rec._LLM_GUESS_CACHE["camera.front_door"]
    assert guess["name"] == "Sam"
    # The card shows, and a label teaches from, the very frame that was judged.
    with open(mods.rec.face_snapshot_path(guess["snapshot_key"]), "rb") as f:
        assert f.read() == base64.b64decode(FRAME)
    row, = mods.rec.recent_faces(fake_hass)
    assert row["snapshot_key"] == guess["snapshot_key"]
    assert mods.rec._RECOGNITION_CACHE == {}


async def test_identify_and_store_no_match_records_nothing(mods, fake_hass, monkeypatch):
    async def _none(hass, image_b64, camera_entity):
        return None
    monkeypatch.setattr(mods.llm, "identify", _none)
    assert await mods.llm.identify_and_store(fake_hass, FRAME, "camera.front") is None
    assert mods.rec._LLM_GUESS_CACHE == {}


# ── §7A: thinking=False, multi-sample lighting refs, Tier-1 short-circuit ────────

class _ThinkingClient:
    def __init__(self, text):
        self._text = text
        self.thinking = "unset"

    def chat(self, *, thinking=None, **kwargs):
        self.thinking = thinking
        return {"text": self._text}


class _NoThinkingClient:
    """A minimal stub whose chat() rejects a `thinking` kwarg (raises TypeError)."""
    def __init__(self, text):
        self._text = text
        self.called = False

    def chat(self, **kwargs):
        if "thinking" in kwargs:
            raise TypeError("unexpected keyword argument 'thinking'")
        self.called = True
        return {"text": self._text}


def test_match_sync_passes_thinking_false(mods):
    mods.fr.add_resident("Sam")
    mods.rec.set_face_reference("Sam", _jpeg())
    client = _ThinkingClient('{"name":"Sam","confidence":80}')
    out = mods.llm._match_sync(client, "m", FRAME)
    assert client.thinking is False
    assert out["name"] == "Sam"


def test_match_sync_falls_back_when_thinking_unsupported(mods):
    mods.fr.add_resident("Sam")
    mods.rec.set_face_reference("Sam", _jpeg())
    client = _NoThinkingClient('{"name":"Sam","confidence":80}')
    out = mods.llm._match_sync(client, "m", FRAME)
    assert client.called is True          # retried without the kwarg
    assert out["name"] == "Sam"


RED, GREEN, BLUE = (230, 20, 20), (20, 200, 20), (20, 20, 230)


def _shows(sheet, color):
    """Whether a photo of this colour is somewhere on the sheet."""
    small = sheet.resize((sheet.width // 8, sheet.height // 8))
    return any(sum(abs(a - b) for a, b in zip(px, color)) < 60
               for px in small.getdata())


def test_every_kind_of_training_photo_reaches_the_model(mods):
    mods.fr.add_resident("Sam")
    assert mods.rec.add_manual_reference_sync("Sam", _jpeg(RED))
    assert mods.rec.add_manual_reference_sync("Sam", _jpeg(GREEN))      # labelled later
    assert mods.rec._auto_enroll_reference_sync("Sam", _jpeg(BLUE), camera="camera.a")
    eyes = _Eyes()
    assert mods.llm._match_sync(eyes, "m", FRAME)["name"] == "Sam"
    sheet, _frame = eyes.images
    assert all(_shows(sheet, c) for c in (RED, GREEN, BLUE))


@pytest.mark.parametrize("people", [1, 3, 8])
def test_always_two_images_however_many_people(mods, people):
    names = [f"Person{i}" for i in range(people)]
    for n in names:
        mods.fr.add_resident(n)
        for _ in range(3):
            assert mods.rec.add_manual_reference_sync(n, _jpeg())
    eyes = _Eyes('{"name": "%s", "confidence": 80}' % names[-1])
    assert mods.llm._match_sync(eyes, "m", FRAME)["name"] == names[-1]
    assert len(eyes.images) == 2
    assert all(f"row {i + 1} = {n}" in eyes.text for i, n in enumerate(names))


def test_a_sideways_phone_photo_is_turned_upright(mods):
    out = io.BytesIO()
    im = Image.new("RGB", (400, 200), RED)
    exif = im.getexif()
    exif[0x0112] = 6                         # stored rotated by 90 degrees
    im.save(out, format="JPEG", exif=exif)
    path = os.path.join(mods.rec.FACE_REF_DIR, "x.jpg")
    os.makedirs(mods.rec.FACE_REF_DIR, exist_ok=True)
    with open(path, "wb") as f:
        f.write(out.getvalue())
    sheet, shown = mods.llm._reference_sheet([("José 李", [path])])
    assert shown == ["José 李"]
    # Upright it is half as wide as tall: nothing right of the middle.
    im = Image.open(io.BytesIO(sheet))
    assert im.getpixel((60, 150))[0] > 180 and im.getpixel((200, 150))[0] < 60


def test_guests_with_photos_are_matched_too(mods):
    mods.gr.set_guest("Bob")
    mods.rec.add_manual_reference_sync("Bob", _jpeg())
    eyes = _Eyes('{"name": "Bob", "confidence": 90}')
    assert mods.llm._match_sync(eyes, "m", FRAME)["name"] == "Bob"


def test_a_guest_entry_for_a_residents_alias_is_not_a_second_person(mods):
    mods.fr.add_resident("Sam")
    mods.fr.add_alias("sam_g", "Sam")
    mods.gr.set_guest("sam_g")
    mods.rec.add_manual_reference_sync("Sam", _jpeg())
    assert mods.llm._known_people() == ["Sam"]
    mods.rec.clear_all_references("sam_g")
    assert mods.rec.reference_count("Sam") == 1


async def test_a_slow_answer_does_not_replace_a_newer_guess(mods, fake_hass, monkeypatch):
    monkeypatch.setattr(mods.llm, "_enabled", lambda: True)

    async def _slow(hass, image_b64, camera_entity):
        mods.rec.remember_llm_guess("front", "Lee", 90)    # meanwhile
        return {"name": "Sam", "confidence": 90.0}
    monkeypatch.setattr(mods.llm, "identify", _slow)
    await mods.llm.identify_and_store(fake_hass, FRAME, "camera.front")
    assert mods.rec._LLM_GUESS_CACHE["camera.front"]["name"] == "Lee"


@pytest.mark.parametrize("client", [_Eyes(""), None])
def test_a_failed_request_is_not_the_same_as_unknown(mods, client):
    mods.fr.add_resident("Sam")
    mods.rec.add_manual_reference_sync("Sam", _jpeg())
    with pytest.raises(mods.llm.MatchError):
        mods.llm._match_sync(client, "m", FRAME)


async def test_a_failed_request_is_logged_and_not_counted(mods, fake_hass, monkeypatch, caplog):
    mods.fr.add_resident("Sam")
    mods.rec.add_manual_reference_sync("Sam", _jpeg())
    monkeypatch.setattr(mods.jc, "get", lambda k, d=None: d if isinstance(d, str) else True)
    mods.llm._last_shadow_cal.clear()
    mods.llm._last_failure_log = 0.0

    async def _no_client(*a, **k):
        return None
    import types
    monkeypatch.setitem(__import__("sys").modules, "jc.camera", types.SimpleNamespace(
        VISION_MODEL="m", async_make_client=_no_client))
    monkeypatch.setattr(__import__("sys").modules["jc"], "camera",
                        __import__("sys").modules["jc.camera"], raising=False)
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Sam", 95.0, _jpeg())
    assert mods.rec._calibration_records("Sam") == []
    assert "face matching failed" in caplog.text


# ── what the household teaches ──────────────────────────────────────────────────

def test_adding_photos_keeps_the_earlier_ones(mods):
    for i in range(10):
        assert mods.rec.add_manual_reference_sync("Sam", _jpeg((i * 20, 0, 0)))
    # The main photo plus the newest _MAX_MANUAL_REFS.
    assert mods.rec.reference_count("Sam") == 1 + mods.rec._MAX_MANUAL_REFS


def test_a_labelled_photo_keeps_the_auto_photo_it_replaces(mods):
    mods.rec._auto_enroll_reference_sync("Sam", _jpeg(BLUE), camera="camera.a")
    assert mods.rec.is_auto_reference("Sam")
    mods.rec.add_manual_reference_sync("Sam", _jpeg(RED))
    assert not mods.rec.is_auto_reference("Sam")
    assert mods.rec.reference_count("Sam") == 2


def test_reassigning_carries_the_labelled_photos(mods):
    for i in range(7):
        mods.rec.add_manual_reference_sync("Wrong", _jpeg((i * 30, 0, 0)))
        mods.rec.add_manual_reference_sync("Right", _jpeg((0, i * 30, 90)))
    assert mods.rec.reassign_references("Wrong", "Right")["moved"] == 7
    assert mods.rec.reference_count("Right") == 14
    assert mods.rec.reference_count("Wrong") == 0


def test_removing_someone_removes_every_photo(mods):
    mods.rec.add_manual_reference_sync("Sam", _jpeg(RED))
    mods.rec.add_manual_reference_sync("Sam", _jpeg(GREEN))
    mods.rec._auto_enroll_reference_sync("Sam", _jpeg(), camera="camera.a")
    assert mods.rec.clear_all_references("Sam") is True
    assert mods.rec.reference_count("Sam") == 0


async def test_the_matcher_is_tested_before_it_sees_the_answer(mods, fake_hass, monkeypatch):
    counts = []

    async def _cal(hass, cam, name, conf, jpeg):
        counts.append(mods.rec.reference_count(name))
    monkeypatch.setattr(mods.llm, "shadow_calibrate", _cal)
    monkeypatch.setattr(mods.jc, "get", lambda k, d=None: True)
    mods.fr.add_resident("Sam")
    await mods.rec._calibrate_then_enroll(fake_hass, "camera.a", "Sam", 95.0, _jpeg())
    assert counts == [0] and mods.rec.reference_count("Sam") == 1


def test_scores_from_self_comparisons_are_dropped(mods):
    with open(mods.rec.CALIBRATION_PATH, "w") as f:
        json.dump({"sam": [
            {"ts": time.time(), "outcome": "agreed", "source": "shadow"},
            {"ts": time.time(), "outcome": "wrong_person", "source": "user_correction"},
        ]}, f)
    assert [r["outcome"] for r in mods.rec._calibration_records("Sam")] == ["wrong_person"]


async def test_identify_and_store_skips_when_tier1_fresh(mods, fake_hass, monkeypatch):
    from datetime import datetime, timezone
    mods.fr.add_resident("Sam")
    monkeypatch.setitem(mods.rec._RECOGNITION_CACHE, "camera.front", {
        "name": "Sam", "confidence": 95.0,
        "ts": datetime.now(timezone.utc).replace(tzinfo=None), "unknown_count": 0})
    called = {"id": False}

    async def _spy(hass, image_b64, camera_entity, **k):
        called["id"] = True
        return {"name": "Sam", "confidence": 80.0}
    monkeypatch.setattr(mods.llm, "identify", _spy)
    assert await mods.llm.identify_and_store(fake_hass, FRAME, "camera.front") is None
    assert called["id"] is False          # Tier 1 leads → no vision tokens
    assert mods.rec._LLM_GUESS_CACHE == {}


# ── §7B: shadow calibration ─────────────────────────────────────────────────────

def _calib_env(mods, tmp_path, monkeypatch, *, flags=True):
    mods.llm._last_shadow_cal.clear()
    for n in mods.fr.residents():
        mods.rec.add_manual_reference_sync(n, _jpeg())
    monkeypatch.setattr(mods.rec, "CALIBRATION_PATH", str(tmp_path / "cal.json"))
    mods.rec._CALIBRATION = {}
    mods.rec._calibration_loaded = False
    monkeypatch.setattr(mods.jc, "get", lambda k, d=None: flags)


async def test_shadow_calibrate_agreed(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")
    _calib_env(mods, tmp_path, monkeypatch)

    async def _m(hass, b64, cam, **k):
        return {"name": "Sam", "confidence": 88.0}
    monkeypatch.setattr(mods.llm, "identify", _m)
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Sam", 90.0, b"img")
    recs = mods.rec._calibration_records("Sam")
    assert len(recs) == 1 and recs[0]["outcome"] == "agreed"


async def test_shadow_calibrate_wrong_person(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")
    mods.fr.add_resident("Lee")
    _calib_env(mods, tmp_path, monkeypatch)

    async def _m(hass, b64, cam, **k):
        return {"name": "Lee", "confidence": 70.0}   # named the wrong resident
    monkeypatch.setattr(mods.llm, "identify", _m)
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Sam", 90.0, b"img")
    assert mods.rec._calibration_records("Sam")[0]["outcome"] == "wrong_person"


async def test_shadow_calibrate_abstained_when_no_match(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")
    _calib_env(mods, tmp_path, monkeypatch)

    async def _none(hass, b64, cam, **k):
        return None
    monkeypatch.setattr(mods.llm, "identify", _none)
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Sam", 90.0, b"img")
    assert mods.rec._calibration_records("Sam")[0]["outcome"] == "abstained"


async def test_shadow_calibrate_runs_without_autotrain(mods, fake_hass, tmp_path, monkeypatch):
    # v9.329.0: measurement is gated on llm_face_recognition ONLY. Autotrain governs
    # only auto-ENROLLMENT, so a setup with recognition on but autotrain off used to
    # record zero samples and the training panel stayed frozen — now it measures.
    mods.fr.add_resident("Sam")

    async def _m(hass, b64, cam, **k):
        return {"name": "Sam", "confidence": 88.0}
    monkeypatch.setattr(mods.llm, "identify", _m)
    _calib_env(mods, tmp_path, monkeypatch, flags=False)
    monkeypatch.setattr(mods.jc, "get",
                        lambda k, d=None: k == "llm_face_recognition")  # recog on, autotrain off
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Sam", 90.0, b"img")
    recs = mods.rec._calibration_records("Sam")
    assert len(recs) == 1 and recs[0]["outcome"] == "agreed"


async def test_shadow_calibrate_disabled_when_recognition_off(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")

    async def _m(hass, b64, cam, **k):
        return {"name": "Sam", "confidence": 88.0}
    monkeypatch.setattr(mods.llm, "identify", _m)
    _calib_env(mods, tmp_path, monkeypatch, flags=False)   # llm_face_recognition off
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Sam", 90.0, b"img")
    assert mods.rec._calibration_records("Sam") == []


async def test_shadow_calibrate_gated_and_throttled(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")

    async def _m(hass, b64, cam, **k):
        return {"name": "Sam", "confidence": 88.0}
    monkeypatch.setattr(mods.llm, "identify", _m)
    _calib_env(mods, tmp_path, monkeypatch)   # llm_face_recognition on

    # Low backend confidence (<85) → nothing (shaky ground truth).
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Sam", 70.0, b"img")
    assert mods.rec._calibration_records("Sam") == []

    # Non-resident expected name → nothing.
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Quentin", 90.0, b"img")
    assert mods.rec._calibration_records("Quentin") == []

    # A valid call records once; a second within the throttle window does not.
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Sam", 90.0, b"img")
    await mods.llm.shadow_calibrate(fake_hass, "camera.front", "Sam", 90.0, b"img")
    assert len(mods.rec._calibration_records("Sam")) == 1


# ── backend-free enrollment calibration (v9.329.0) ──────────────────────────────

async def test_calibrate_enrollment_agreed(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")
    _calib_env(mods, tmp_path, monkeypatch)

    async def _m(hass, b64, cam, **k):
        return {"name": "Sam", "confidence": 82.0}
    monkeypatch.setattr(mods.llm, "identify", _m)
    await mods.llm.calibrate_enrollment(fake_hass, "Sam", "ZnJhbWU=", {"Sam": ["/a.jpg"]})
    recs = mods.rec._calibration_records("Sam")
    assert len(recs) == 1
    assert recs[0]["outcome"] == "agreed" and recs[0]["source"] == "enroll"


async def test_calibrate_enrollment_wrong_person(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")
    mods.fr.add_resident("Lee")
    _calib_env(mods, tmp_path, monkeypatch)

    async def _m(hass, b64, cam, **k):
        return {"name": "Lee", "confidence": 70.0}   # the matcher confuses them
    monkeypatch.setattr(mods.llm, "identify", _m)
    await mods.llm.calibrate_enrollment(
        fake_hass, "Sam", "ZnJhbWU=", {"Sam": ["/a.jpg"], "Lee": ["/b.jpg"]})
    assert mods.rec._calibration_records("Sam")[0]["outcome"] == "wrong_person"


async def test_calibrate_enrollment_abstains_when_no_match(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")
    _calib_env(mods, tmp_path, monkeypatch)

    async def _none(hass, b64, cam, **k):
        return None
    monkeypatch.setattr(mods.llm, "identify", _none)
    await mods.llm.calibrate_enrollment(fake_hass, "Sam", "ZnJhbWU=", {"Sam": ["/a.jpg"]})
    assert mods.rec._calibration_records("Sam")[0]["outcome"] == "abstained"


async def test_calibrate_enrollment_skips_without_prior_ref(mods, fake_hass, tmp_path, monkeypatch):
    # No prior reference of the enrolling resident in the hold-out snapshot → there
    # is nothing to score the new photo against → no sample. This is what stops an
    # upload being scored against itself and inflating accuracy.
    mods.fr.add_resident("Sam")
    _calib_env(mods, tmp_path, monkeypatch)
    called = {"id": False}

    async def _m(hass, b64, cam, **k):
        called["id"] = True
        return {"name": "Sam", "confidence": 95.0}
    monkeypatch.setattr(mods.llm, "identify", _m)
    await mods.llm.calibrate_enrollment(fake_hass, "Sam", "ZnJhbWU=", {"Lee": ["/b.jpg"]})
    assert called["id"] is False
    assert mods.rec._calibration_records("Sam") == []


async def test_calibrate_enrollment_disabled_when_recognition_off(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")
    _calib_env(mods, tmp_path, monkeypatch, flags=False)   # llm_face_recognition off

    async def _m(hass, b64, cam, **k):
        return {"name": "Sam", "confidence": 95.0}
    monkeypatch.setattr(mods.llm, "identify", _m)
    await mods.llm.calibrate_enrollment(fake_hass, "Sam", "ZnJhbWU=", {"Sam": ["/a.jpg"]})
    assert mods.rec._calibration_records("Sam") == []


async def test_calibrate_enrollment_ignores_a_failed_request(mods, fake_hass, tmp_path, monkeypatch):
    mods.fr.add_resident("Sam")
    _calib_env(mods, tmp_path, monkeypatch)

    async def _down(hass, b64, cam, **k):
        raise mods.llm.MatchError("provider down")
    monkeypatch.setattr(mods.llm, "identify", _down)
    await mods.llm.calibrate_enrollment(fake_hass, "Sam", "ZnJhbWU=", {"Sam": ["/a.jpg"]})
    assert mods.rec._calibration_records("Sam") == []
