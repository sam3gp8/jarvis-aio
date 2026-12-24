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
