"""M21 gap 19 — the JARVIS AI Task entity (the HA platform shell).

HA's AI Task platform lets an automation, script or the dashboard hand one job to an
AI entity. Registering this entity means the household keeps JARVIS as its single AI
*inside* ordinary automations, rather than adding a second conversation integration
beside it.

This module is the thin Home-Assistant-facing shell: it subclasses HA's
``AITaskEntity`` and so can only be imported inside real HA. All the logic that can be
reasoned about without HA — the governance gate, the restricted-audience rule for
attachments, the structured-output prompt/parse, the M11 claim typing and the
cloud-only image gate — lives in :mod:`ai_task_core`, which is pure and unit-tested.

Guarantees (see the core module for the rationale):
  * Off by default, turned on from the panel (``ai_task_enabled``).
  * Generates data/images only. No conversation, **no actuator, no service call** —
    device changes still go through the authority-gated agent tools.
  * Local-first: the data/evaluate path never needs a cloud provider. Attachments
    run through the Vision role, and because an AI Task has no requester the privacy
    guard treats its audience as restricted (no private-room snapshot).
"""
from __future__ import annotations

import logging
from typing import Optional

from homeassistant.components.ai_task import (
    AITaskEntity,
    AITaskEntityFeature,
    GenDataTask,
    GenDataTaskResult,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ai_task_core as core
from .const import CONF_MODEL, DEFAULT_MODEL, DOMAIN

_LOGGER = logging.getLogger(__name__)

# Drawing takes far longer than text.
_IMAGE_TIMEOUT_S = 180

_FEATURE_BY_NAME = {
    "GENERATE_DATA": AITaskEntityFeature.GENERATE_DATA,
    "SUPPORT_ATTACHMENTS": AITaskEntityFeature.SUPPORT_ATTACHMENTS,
    "GENERATE_IMAGE": AITaskEntityFeature.GENERATE_IMAGE,
}


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Register the JARVIS AI Task entity. It is always registered so the switch is
    live-toggleable; when ``ai_task_enabled`` is off the entity refuses each job with
    a clear reason rather than disappearing."""
    async_add_entities([JarvisAITaskEntity(hass, config_entry)])


class JarvisAITaskEntity(AITaskEntity):
    """JARVIS as an HA AI Task provider — structured data and evaluation, offline
    first, backed by the same provider stack as the conversation agent."""

    _attr_has_entity_name = True
    _attr_name = "JARVIS AI Task"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_ai_task"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="JARVIS",
            manufacturer="Stark Industries",
            model="JARVIS AI Assistant",
        )

    @property
    def supported_features(self):
        """Read live, so setting an image provider in the panel takes effect
        without a restart."""
        features = AITaskEntityFeature(0)
        for name in core.supported_feature_names(self.hass):
            features |= _FEATURE_BY_NAME[name]
        return features

    # ── helpers ───────────────────────────────────────────────────────────────

    def _client(self):
        shared = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {})
        return shared.get("client")

    def _model(self) -> str:
        try:
            from . import jarvis_config
            return jarvis_config.get(CONF_MODEL, DEFAULT_MODEL) or DEFAULT_MODEL
        except Exception:
            return DEFAULT_MODEL

    async def _image_parts_for(self, attachments) -> list:
        """Resolve supported image attachments to vision content parts, applying the
        restricted-audience privacy rule. Private-room camera snapshots are refused
        (an AI Task has no requester). Returns a list of ``image_url`` parts."""
        import base64

        from homeassistant.components import media_source

        parts: list = []
        for att in attachments or []:
            mcid = getattr(att, "media_content_id", "") or ""
            mime = getattr(att, "mime_type", "") or ""
            is_private = self._is_private_room_snapshot(mcid)
            allow, reason = core.attachment_decision(
                mcid, is_private_room=is_private, audience_restricted=True)
            if not allow:
                raise HomeAssistantError(reason)
            if not mime.startswith("image/"):
                # non-image attachments aren't part of the vision path
                continue
            try:
                item = await media_source.async_resolve_media(
                    self.hass, mcid, None)
                data = await self.hass.async_add_executor_job(
                    _read_bytes, getattr(att, "path", None))
                if data is None and getattr(item, "url", None):
                    continue  # a URL we can't inline offline — skip rather than leak
                b64 = base64.b64encode(data).decode("ascii")
                parts.append({"type": "image_url",
                              "image_url": {"url": f"data:{mime};base64,{b64}"}})
            except HomeAssistantError:
                raise
            except Exception as err:  # pragma: no cover - defensive
                _LOGGER.debug("AI Task attachment skipped: %s", err)
        return parts

    def _is_private_room_snapshot(self, media_content_id: str) -> bool:
        """Does this camera attachment show a private-room camera? Resolves the
        camera's HA area and defers to the pure rule. Fails CLOSED — if we can't
        tell, treat it as private (so it's refused)."""
        mcid = str(media_content_id or "")
        if "camera" not in mcid.lower():
            return False
        eid = _camera_entity_from_mcid(mcid)
        if not eid:
            return True  # a camera attachment we can't resolve → fail closed
        area_id = None
        area_name = ""
        try:
            from . import audio_routing
            area_id = audio_routing.entity_area(self.hass, eid)
            if area_id:
                from homeassistant.helpers import area_registry as ar
                reg = ar.async_get(self.hass)
                area = reg.async_get_area(area_id)
                area_name = getattr(area, "name", "") or ""
        except Exception:
            pass
        bedrooms = ()
        try:
            bedrooms = self.entry.options.get(
                "bedroom_areas", self.entry.data.get("bedroom_areas", [])) or ()
        except Exception:
            bedrooms = ()
        return core.looks_private_room(area_name, area_id=area_id,
                                       bedroom_area_ids=bedrooms)

    # ── AI Task platform API ────────────────────────────────────────────────────

    async def _async_generate_data(
        self, task: GenDataTask, chat_log
    ) -> GenDataTaskResult:
        if not core.enabled(self.hass):
            raise HomeAssistantError(
                "JARVIS AI Task is turned off. Turn it on in Settings → Conversation.")
        client = self._client()
        if client is None:
            raise HomeAssistantError("JARVIS's AI provider isn't ready yet.")

        structure = getattr(task, "structure", None)
        msgs = core.build_data_messages(getattr(task, "instructions", ""), structure)

        image_parts = await self._image_parts_for(getattr(task, "attachments", None))
        if image_parts:
            # fold the images into the user turn for the Vision role
            msgs[-1]["content"] = image_parts + [
                {"type": "text", "text": msgs[-1]["content"]}]

        model = self._model()
        try:
            res = await self.hass.async_add_executor_job(
                lambda: client.chat(messages=msgs, max_tokens=900, model_override=model))
        except Exception as err:
            raise HomeAssistantError(f"JARVIS couldn't generate that: {err}") from err

        text = res.get("text") if isinstance(res, dict) else str(res)
        data, ok, note = core.parse_data_response(text, structure)
        prov = core.provenance(getattr(client, "name", "?"), model)
        _LOGGER.debug("AI Task generate_data: ok=%s note=%s provenance=%s",
                      ok, note, prov)
        if not ok:
            raise HomeAssistantError(note or "JARVIS couldn't produce the requested "
                                            "structured data.")
        return GenDataTaskResult(
            conversation_id=chat_log.conversation_id,
            data=data,
        )

    async def _async_generate_image(self, task, chat_log):
        import aiohttp
        from homeassistant.components.ai_task import GenImageTaskResult
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        from . import ha_secrets

        if not core.enabled(self.hass):
            raise HomeAssistantError(
                "JARVIS AI Task is turned off. Turn it on in Settings → Conversation.")
        available, reason = core.image_generation_available(self.hass)
        if not available:
            raise HomeAssistantError(reason)
        if getattr(task, "attachments", None):
            # Never send someone's picture out for a job that would ignore it.
            raise HomeAssistantError(
                "JARVIS can draw from a description but can't edit an attached image.")
        provider, model = core.image_target(self.hass)
        api_key = await ha_secrets.async_get_provider_key(self.hass, provider)
        if not api_key:
            raise HomeAssistantError(
                f"There's no {provider} API key. Add one in Settings → LLM.")
        req = core.image_request(provider, model, task.instructions, api_key)
        try:
            async with async_get_clientsession(self.hass).post(
                req["url"], headers=req["headers"], json=req["json"],
                timeout=aiohttp.ClientTimeout(total=_IMAGE_TIMEOUT_S),
            ) as resp:
                body = await resp.json(content_type=None)
                status = resp.status
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(
                f"JARVIS couldn't reach {provider} to draw that: "
                f"{type(err).__name__}") from err
        if status >= 400:
            detail = body.get("error") if isinstance(body, dict) else None
            detail = detail.get("message") if isinstance(detail, dict) else detail
            raise HomeAssistantError(
                f"{provider} refused the image request ({status}): "
                f"{str(detail or 'no reason given')[:300]}")
        try:
            data, mime, revised = core.parse_image_response(provider, body)
        except ValueError as err:
            raise HomeAssistantError(f"JARVIS couldn't draw that: {err}") from err
        return GenImageTaskResult(
            image_data=data,
            conversation_id=chat_log.conversation_id,
            mime_type=mime,
            model=model,
            revised_prompt=revised,
        )


def _camera_entity_from_mcid(media_content_id: str) -> Optional[str]:
    """Pull a ``camera.*`` entity id out of a ``media-source://camera/...`` id."""
    mcid = str(media_content_id or "")
    idx = mcid.find("camera.")
    if idx >= 0:
        tail = mcid[idx:]
        for sep in ("/", "?", "#"):
            cut = tail.find(sep)
            if cut >= 0:
                tail = tail[:cut]
        return tail or None
    return None


def _read_bytes(path) -> Optional[bytes]:
    if not path:
        return None
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except Exception:
        return None
