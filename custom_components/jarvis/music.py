"""#593: native Music Assistant playback — the engine behind the ``play_music``
tool.

JARVIS's built-in media controls only did transport and volume (play/pause/
next, volume_set). They could not *start* music. This adds the ability to play
a song, artist, album, playlist or radio station on a speaker, through Home
Assistant's ``music_assistant`` integration (``music_assistant.play_media``).

The hard part — and the thing every community patch on #593 kept getting wrong
— is choosing the right speaker *without letting the model guess entity ids*
(small models hallucinate ``media_player.kitchen_speaker`` that doesn't exist).
So the model only says *what* to play and, optionally, a room/speaker *name*;
this module resolves *where*, deterministically:

    1. an explicit ``target`` that names a Music Assistant player  → that player
    2. an explicit ``target`` that names an area (room)            → best MA
       player in that room
    3. no target: the room the command was spoken in (follow-me)
    4. nothing suitable → a clear error, never a blind cross-room guess

Only ``music_assistant`` ``media_player`` entities are candidates, because
``music_assistant.play_media`` only accepts those (targeting a raw ESPHome/
Squeezelite player fails with "entities are missing"). Within a room a real
speaker is preferred over a TV. If a plain-text query doesn't resolve,
``music_assistant.search`` is used to turn it into a playable URI first.

Fail-soft: every path returns a dict, never raises.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

_LOGGER = logging.getLogger(__name__)

MA_DOMAIN = "music_assistant"
MEDIA_TYPES = ("track", "artist", "album", "playlist", "radio")


# ── name matching ─────────────────────────────────────────────────────────────

def _norm(value: Optional[str]) -> str:
    """Lowercase, turn separators into spaces, collapse runs — for lenient,
    locale-agnostic name matching ('Living_Room' == 'living room')."""
    if not value:
        return ""
    out = str(value).strip().lower()
    for ch in ("_", "-", ".", ":", "/"):
        out = out.replace(ch, " ")
    return " ".join(out.split())


# ── registries (lazy; faithful to the stubs the test harness installs) ────────

def _entity_registry(hass):
    from homeassistant.helpers import entity_registry as er
    return er.async_get(hass)


def _area_registry(hass):
    from homeassistant.helpers import area_registry as ar
    return ar.async_get(hass)


def _device_registry(hass):
    from homeassistant.helpers import device_registry as dr
    return dr.async_get(hass)


def _ma_players(hass) -> list:
    """Every enabled Music Assistant ``media_player`` registry entry — the only
    valid targets for ``music_assistant.play_media``."""
    ent_reg = _entity_registry(hass)
    out = []
    for ent in list(getattr(ent_reg, "entities", {}).values()):
        if getattr(ent, "domain", None) != "media_player":
            continue
        if getattr(ent, "platform", None) != MA_DOMAIN:
            continue
        if getattr(ent, "disabled", False):
            continue
        out.append(ent)
    return out


def _area_of(hass, entity_id: str) -> Optional[str]:
    """Area for an entity: its own area, else its device's. None if unassigned."""
    try:
        ent = _entity_registry(hass).async_get(entity_id)
        if ent is None:
            return None
        if getattr(ent, "area_id", None):
            return ent.area_id
        dev_id = getattr(ent, "device_id", None)
        if dev_id:
            dev = _device_registry(hass).async_get(dev_id)
            if dev and getattr(dev, "area_id", None):
                return dev.area_id
    except Exception as exc:  # pragma: no cover - registry quirk
        _LOGGER.debug("area lookup failed for %s: %s", entity_id, exc)
    return None


def _area_name(hass, area_id: Optional[str]) -> Optional[str]:
    if not area_id:
        return None
    try:
        area = _area_registry(hass).async_get_area(area_id)
        return area.name if area else None
    except Exception:
        return None


def _caller_area(hass, *, satellite_id: Optional[str],
                 device_id: Optional[str]) -> Optional[str]:
    """The area the voice command came from — the satellite's, else its
    device's. This is the 'follow-me' anchor."""
    if satellite_id:
        area = _area_of(hass, satellite_id)
        if area:
            return area
    if device_id:
        try:
            dev = _device_registry(hass).async_get(device_id)
            if dev and getattr(dev, "area_id", None):
                return dev.area_id
        except Exception:
            pass
    return None


def caller_area_name(hass, *, device_id: Optional[str] = None,
                     satellite_id: Optional[str] = None) -> Optional[str]:
    """Friendly NAME of the area a voice command came from — the device's area
    first (most reliable), then the satellite's — or None. The shared "which room
    am I in" anchor: room-aware context (conversation.py) and room-scoped bulk
    control (#675) resolve the same room this way. Never raises."""
    if device_id:
        try:
            dev = _device_registry(hass).async_get(device_id)
            aid = getattr(dev, "area_id", None) if dev else None
            nm = _area_name(hass, aid)
            if nm:
                return nm
        except Exception:
            pass
    if satellite_id:
        try:
            nm = _area_name(hass, _area_of(hass, satellite_id))
            if nm:
                return nm
        except Exception:
            pass
    return None


def _rank(hass, ent) -> int:
    """Prefer a real speaker over a TV when a room has several MA players."""
    st = hass.states.get(ent.entity_id)
    dc = (st.attributes.get("device_class") if st else None) or ""
    if dc == "speaker":
        return 2
    if dc == "tv":
        return 0
    return 1


def _best_in_area(hass, players: list, area_id: str) -> Optional[str]:
    cands = [e for e in players if _area_of(hass, e.entity_id) == area_id]
    if not cands:
        return None
    cands.sort(key=lambda e: _rank(hass, e), reverse=True)
    return cands[0].entity_id


def _match_target(hass, target: str, players: list):
    """Resolve an explicit ``target`` NAME to ``('player', entity_id)`` or
    ``('area', area_id)``. Name-based only — the model never supplies an
    entity id, so it can't hallucinate one. Exact matches win over substring
    ones, and a room wins over a same-named player. ``None`` → matches nothing
    (the caller then errors rather than guessing)."""
    nt = _norm(target)
    if not nt:
        return None
    areas = list(getattr(_area_registry(hass), "areas", {}).values())

    def _fname(ent):
        st = hass.states.get(ent.entity_id)
        return _norm(st.attributes.get("friendly_name") if st else None)

    def _eid(ent):
        return _norm(ent.entity_id.split(".", 1)[-1])

    # exact player
    for ent in players:
        if nt == _fname(ent) or nt == _eid(ent):
            return ("player", ent.entity_id)
    # exact area
    for area in areas:
        if nt == _norm(area.name):
            return ("area", area.id)
    # substring area
    for area in areas:
        an = _norm(area.name)
        if an and (nt in an or an in nt):
            return ("area", area.id)
    # substring player (last: a room beats a same-named player)
    for ent in players:
        fn = _fname(ent)
        if (fn and nt in fn) or nt in _eid(ent):
            return ("player", ent.entity_id)
    return None


def _rooms_with_players(hass, players: list) -> str:
    names: list[str] = []
    for e in players:
        n = _area_name(hass, _area_of(hass, e.entity_id))
        if n and n not in names:
            names.append(n)
    return ", ".join(names) if names else "another room"


# ── playback ──────────────────────────────────────────────────────────────────

def _config_entry_id(hass, entity_id: str) -> Optional[str]:
    try:
        ent = _entity_registry(hass).async_get(entity_id)
        return getattr(ent, "config_entry_id", None) if ent else None
    except Exception:
        return None


def _first_uri(res: Any, media_type: Optional[str]) -> Optional[str]:
    """Pull the first item's URI out of a ``music_assistant.search`` response.

    The response is keyed by media type (``tracks``/``artists``/…); be tolerant
    of exact shape across MA versions by scanning the preferred bucket first,
    then any list bucket, then a flat ``results`` list."""
    if not isinstance(res, dict):
        return None
    buckets: list = []
    if media_type:
        for key in (media_type + "s", media_type):
            if isinstance(res.get(key), list):
                buckets.append(res[key])
    if isinstance(res.get("results"), list):
        buckets.append(res["results"])
    for value in res.values():
        if isinstance(value, list):
            buckets.append(value)
    for items in buckets:
        for item in items:
            if isinstance(item, dict):
                uri = item.get("uri") or item.get("item_id")
                if uri:
                    return str(uri)
    return None


async def _search_uri(hass, entity_id: str, query: str,
                      media_type: Optional[str]) -> Optional[str]:
    """Resolve ``query`` to a playable URI via ``music_assistant.search``.

    Uses the current service contract (``config_entry_id`` + ``name`` — not the
    ``search_query`` earlier patches used — with ``limit``). Best-effort: any
    problem returns ``None`` and the caller surfaces the original failure."""
    if not hass.services.has_service(MA_DOMAIN, "search"):
        return None
    cfg = _config_entry_id(hass, entity_id)
    if not cfg:
        return None
    data: dict = {"config_entry_id": cfg, "name": query, "limit": 1}
    if media_type:
        data["media_type"] = [media_type]
    try:
        res = await hass.services.async_call(
            MA_DOMAIN, "search", data, blocking=True, return_response=True)
    except Exception as exc:
        _LOGGER.debug("music_assistant.search failed: %s", exc)
        return None
    return _first_uri(res, media_type)


async def _play_on(hass, entity_id: str, query: str,
                   media_type: Optional[str], area_id: Optional[str]) -> dict:
    data: dict = {"entity_id": entity_id, "media_id": query, "enqueue": "replace"}
    if media_type:
        data["media_type"] = media_type
    ok: dict = {"status": "playing", "player": entity_id, "query": query}
    room = _area_name(hass, area_id)
    if room:
        ok["room"] = room
    try:
        await hass.services.async_call(MA_DOMAIN, "play_media", data, blocking=True)
        return ok
    except Exception as exc:
        _LOGGER.debug("play_media(%r) failed: %s; trying search", query, exc)
    uri = await _search_uri(hass, entity_id, query, media_type)
    if uri:
        try:
            data["media_id"] = uri
            await hass.services.async_call(
                MA_DOMAIN, "play_media", data, blocking=True)
            ok["resolved"] = uri
            return ok
        except Exception as exc:
            _LOGGER.debug("play_media(uri=%s) failed: %s", uri, exc)
    return {"error": "Couldn't find or play '%s'." % query}


async def play(hass, query: str, *, media_type: Optional[str] = None,
               target: Optional[str] = None,
               caller_satellite_id: Optional[str] = None,
               caller_device_id: Optional[str] = None) -> dict:
    """Resolve a Music Assistant speaker and start playback. Returns a result
    dict (``{status, player, query[, room, resolved]}`` or ``{error}``); never
    raises."""
    if hass is None:
        return {"error": "no hass"}
    query = str(query or "").strip()
    if not query:
        return {"error": "no music query given"}
    try:
        if not hass.services.has_service(MA_DOMAIN, "play_media"):
            return {"error": "Music Assistant isn't set up in Home Assistant "
                             "(its play_media action is unavailable)."}
    except Exception:
        return {"error": "Music Assistant isn't available."}

    try:
        players = _ma_players(hass)
    except Exception as exc:
        _LOGGER.debug("MA player enumeration failed: %s", exc)
        players = []
    if not players:
        return {"error": "No Music Assistant speakers are set up."}

    mt = _norm(media_type)
    mt = mt if mt in MEDIA_TYPES else None

    target = (str(target).strip() if target else "")
    target_entity: Optional[str] = None
    chosen_area: Optional[str] = None

    # 1/2. explicit room or speaker name from the model.
    if target:
        match = _match_target(hass, target, players)
        if match is None:
            return {"error": "I couldn't find a room or Music Assistant speaker "
                             "called '%s'." % target}
        kind, value = match
        if kind == "player":
            target_entity = value
        else:
            chosen_area = value
            target_entity = _best_in_area(hass, players, value)
            if not target_entity:
                return {"error": "There's no Music Assistant speaker in %s."
                                 % (_area_name(hass, value) or "that room")}

    # 3. follow-me: the room the command was spoken in.
    if not target_entity and (caller_satellite_id or caller_device_id):
        area = _caller_area(hass, satellite_id=caller_satellite_id,
                            device_id=caller_device_id)
        if area:
            chosen_area = area
            target_entity = _best_in_area(hass, players, area)
            if not target_entity:
                return {"error": "There's no Music Assistant speaker in %s — "
                                 "say which room to play in."
                                 % (_area_name(hass, area) or "this room")}

    # 4. no room context at all (e.g. the chat panel): only act if unambiguous.
    if not target_entity:
        if not target and len(players) == 1:
            target_entity = players[0].entity_id
        else:
            return {"error": "Which room? I have Music Assistant speakers in %s."
                             % _rooms_with_players(hass, players)}

    return await _play_on(hass, target_entity, query, mt, chosen_area)
