"""Features that depend on Home Assistant's own internals, checked against real
Home Assistant: a fake can't notice that a helper we import doesn't exist."""
import base64
import types

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component

from custom_components.jarvis import ai_task_core, home_admin

PNG = b"\x89PNG fake"


async def test_automation_trace_is_read(hass):
    assert await async_setup_component(hass, "automation", {"automation": {
        "id": "porch_1", "alias": "Porch light",
        "triggers": [{"trigger": "event", "event_type": "go"}],
        "actions": [{"action": "nope.missing"}],
    }})
    await hass.async_block_till_done()
    hass.bus.async_fire("go")
    await hass.async_block_till_done()

    res = await home_admin.report(hass, "trace", "automation.porch_light")
    assert res["count"] == 1, res
    assert res["traces"][0]["error"]
    assert res["traces"][0]["started"]


async def test_item_without_runs_says_so(hass):
    assert await async_setup_component(hass, "trace", {})
    res = await home_admin.report(hass, "trace", "automation.never")
    assert res["traces"] == [] and "No recorded" in res["note"]


@pytest.fixture
def entity(hass, monkeypatch):
    pytest.importorskip("hassil", reason="HA's conversation requirements")
    from custom_components.jarvis import ai_task, ha_secrets

    async def key(_hass, provider):
        return f"{provider}-key"
    monkeypatch.setattr(ha_secrets, "async_get_provider_key", key)
    cfg = {"ai_task_enabled": True, "ai_task_image_provider": "openai"}
    hass.data["jarvis"] = {"e": {"runtime_config": cfg}}
    ent = ai_task.JarvisAITaskEntity(
        hass, types.SimpleNamespace(entry_id="e", options={}, data={}))
    ent.cfg = cfg
    return ent


def _draw(ent, attachments=None):
    from homeassistant.components.ai_task import GenImageTask
    return ent._async_generate_image(
        GenImageTask(name="t", instructions="a red door", attachments=attachments),
        types.SimpleNamespace(conversation_id="c"))


async def test_openai_image(entity, aioclient_mock):
    aioclient_mock.post("https://api.openai.com/v1/images/generations", json={
        "output_format": "webp",
        "data": [{"b64_json": base64.b64encode(PNG).decode()}]})
    res = await _draw(entity)
    assert (res.image_data, res.mime_type) == (PNG, "image/webp")
    assert res.model == ai_task_core.IMAGE_MODELS["openai"]
    _, _, body, headers = aioclient_mock.mock_calls[0]
    assert body["prompt"] == "a red door"
    assert headers["Authorization"] == "Bearer openai-key"


async def test_gemini_image_with_a_chosen_model(entity, aioclient_mock):
    entity.cfg["ai_task_image_provider"] = "Gemini:some-image-model"
    aioclient_mock.post(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "some-image-model:generateContent",
        json={"candidates": [{"content": {"parts": [
            {"text": "Here:"},
            {"inlineData": {"mimeType": "image/png",
                            "data": base64.b64encode(PNG).decode()}}]}}]})
    res = await _draw(entity)
    assert (res.image_data, res.mime_type) == (PNG, "image/png")


async def test_image_failures_are_explained(entity, aioclient_mock):
    aioclient_mock.post("https://api.openai.com/v1/images/generations",
                        status=400, json={"error": {"message": "no credit"}})
    with pytest.raises(HomeAssistantError, match="no credit"):
        await _draw(entity)
    with pytest.raises(HomeAssistantError, match="can't edit"):
        await _draw(entity, attachments=[object()])
    entity.cfg["ai_task_enabled"] = False
    with pytest.raises(HomeAssistantError, match="turned off"):
        await _draw(entity)


async def test_image_feature_follows_the_setting(entity):
    from homeassistant.components.ai_task import AITaskEntityFeature as F
    assert entity.supported_features & F.GENERATE_IMAGE
    entity.cfg["ai_task_image_provider"] = "groq"
    assert not entity.supported_features & F.GENERATE_IMAGE


# ── Faces tab: what the panel sends has to get past HA's own message check ─────

@pytest.fixture
def faces(hass, tmp_path, monkeypatch):
    from custom_components.jarvis import face_roster, guest_roster, recognition, websocket
    for mod, attr, name in ((face_roster, "ROSTER_PATH", "r.json"),
                            (guest_roster, "ROSTER_PATH", "g.json"),
                            (recognition, "FACE_REF_DIR", "refs"),
                            (recognition, "CALIBRATION_PATH", "cal.json")):
        monkeypatch.setattr(mod, attr, str(tmp_path / name))
    for mod in (face_roster, guest_roster):
        mod._loaded, mod._roster = False, {}
    recognition._CALIBRATION, recognition._calibration_loaded = {}, False
    monkeypatch.setattr(websocket, "jarvis_log", lambda *a, **k: None)
    websocket.websocket_api.async_register_command(hass, websocket.ws_faces)
    face_roster.add_resident("Sam")
    face_roster.add_resident("Lee")
    return recognition


async def test_faces_labels_corrections_and_moves(hass, faces, hass_ws_client, monkeypatch):
    from custom_components.jarvis import llm_recognition
    assert await async_setup_component(hass, "websocket_api", {})
    client = await hass_ws_client(hass)
    photo = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8photo").decode()

    async def send(**msg):
        await client.send_json_auto_id({"type": "jarvis/faces", **msg})
        res = await client.receive_json()
        assert res["success"], res
        return res["result"]

    tested = []

    async def _identify(hass, b64, cam, *, photos, strict):
        tested.append({n: len(p) for n, p in photos.items()})
        return {"name": "Lee", "confidence": 90.0}
    monkeypatch.setattr(llm_recognition, "_enabled", lambda: True)
    monkeypatch.setattr(llm_recognition, "identify", _identify)

    faces.remember_llm_guess("porch", "Sam", 80)
    await send(action="set_reference", name="Lee", image=photo, guessed="Sam",
               camera_entity="camera.porch")
    assert [r["outcome"] for r in faces._calibration_records("Sam")] == ["wrong_person"]
    assert "camera.porch" not in faces._LLM_GUESS_CACHE

    # Pressing "yes" twice counts once and stores one photo.
    faces.remember_llm_guess("porch", "Sam", 80)
    for _ in range(2):
        await send(action="set_reference", name="Sam", image=photo, guessed="Sam",
                   camera_entity="camera.porch")
    assert [r["outcome"] for r in faces._calibration_records("Sam")] == [
        "wrong_person", "agreed"]
    assert faces.reference_count("Sam") == 1

    # Someone new is remembered as a guest, never as a resident.
    res = await send(action="set_reference", name="Bob", image=photo)
    assert "Bob" in [g["name"] for g in res["guests"]] and "Bob" not in res["residents"]

    await client.send_json_auto_id({"type": "jarvis/faces", "action": "reassign",
                                    "from_name": "Bob", "to_name": "Leee"})
    assert not (await client.receive_json())["success"]
    assert faces.reference_count("Bob") == 1
    res = await send(action="reassign", from_name="Bob", to_name="Lee")
    # Lee already had this very photo, so there is still one.
    assert res["reference_counts"]["Lee"] == 1 and res["reference_counts"]["Bob"] == 0

    await send(action="set_reference", name="Ann", image=photo)
    await send(action="remove_guest", name="Ann")
    assert faces.reference_count("Ann") == 0

    # A new photo is scored once against the ones stored before it, never itself.
    await hass.async_block_till_done()
    tested.clear()
    other = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8other").decode()
    for _ in range(2):
        await send(action="set_reference", name="Lee", image=other)
    await hass.async_block_till_done()
    assert tested == [{"Sam": 1, "Lee": 1}] or tested == [{"Lee": 1, "Sam": 1}]
    assert faces._calibration_records("Lee")[-1]["source"] == "enroll"
    assert faces.reference_count("Lee") == 2
