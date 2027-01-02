"""
JARVIS — Audio routing (v5.7.00, area-registry-driven).

HA's area registry is the source of truth. JARVIS reads areas, the entities
assigned to each, and routes audio based on what's physically where.

What JARVIS recognizes per area:
  - SATELLITES:  entities with domain 'assist_satellite' (ears, never output)
  - SPEAKERS:    entities with domain 'media_player' (mouths)
  - PRESENCE:    entities with domain 'binary_sensor', device_class 'occupancy'
                 (mmWave, motion, or any occupancy detector)

The user's ONLY routing config is:
  - bedroom_areas:  list of HA area_ids flagged for sleep detection
  - broadcast_group: single media_player entity for critical/high urgency
                     (typically the "home" Cast group)

Routing rules:

  REPLY (someone spoke to a satellite):
    1. Get the satellite's area.
    2. Find a media_player in that same area → speak there.
    3. If no speaker in that area → speak through the satellite itself
       (its own built-in speaker). Per Sam's directive: "if the satellite
       is the only thing in earshot, it wins."

  OBSERVER (proactive announcement):
    Urgency CRITICAL (smoke/leak/door forced):
      → broadcast_group, overrides sleep state, always
    Urgency HIGH (doorbell, security event):
      → broadcast_group if someone is home; else mobile notification
    Urgency MEDIUM:
      → speaker in the room where presence is detected;
         fallback to broadcast_group if no presence detected and someone is home;
         fallback to mobile notification if nobody home
    Urgency LOW:
      → speaker in the room where presence is detected;
         silent (queue) if no local presence — don't interrupt from another room

  BROADCAST (briefing, sentinel, doorbell — explicit group announcement):
      → broadcast_group; if not set, fall back to all media_players across all
         non-bedroom areas (aggregate).

Routing always EXCLUDES voice satellites from being output targets, except
the explicit "satellite fallback" case in REPLY above.
"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)

_LOGGER = logging.getLogger(__name__)


# ─── Entity / area resolution helpers ────────────────────────────────────────

def entity_area(hass: HomeAssistant, entity_id: str) -> Optional[str]:
    """Return the HA area_id for an entity (direct, or via its device).
    Returns None if no area is assigned."""
    try:
        ent_reg = er.async_get(hass)
        ent = ent_reg.async_get(entity_id)
        if ent is None:
            return None
        if ent.area_id:
            return ent.area_id
        if ent.device_id:
            dev_reg = dr.async_get(hass)
            dev = dev_reg.async_get(ent.device_id)
            if dev and dev.area_id:
                return dev.area_id
    except Exception as exc:
        _LOGGER.debug("area lookup failed for %s: %s", entity_id, exc)
    return None


def _entities_by_domain(
    hass: HomeAssistant, domain: str
) -> list[str]:
    """Return all entity_ids for a given domain."""
    return [s.entity_id for s in hass.states.async_all(domain)]


def _entities_by_domain_and_device_class(
    hass: HomeAssistant, domain: str, device_class: str
) -> list[str]:
    """Return all entity_ids for (domain, device_class)."""
    out = []
    for s in hass.states.async_all(domain):
        dc = s.attributes.get("device_class")
        if dc == device_class:
            out.append(s.entity_id)
    return out


# ─── Per-area discovery ──────────────────────────────────────────────────────

def satellites_in_area(hass: HomeAssistant, area_id: str) -> list[str]:
    """All assist_satellite entities whose area matches."""
    return [
        e for e in _entities_by_domain(hass, "assist_satellite")
        if entity_area(hass, e) == area_id
    ]


def satellite_for_speaker(
    hass: HomeAssistant, speaker_entity_id: Optional[str]
) -> Optional[str]:
    """The best assist_satellite to open the mic through for a given target
    speaker (#400 #6) — the satellite on the SAME device as the speaker first,
    then any satellite in the SAME area, else None.

    Lets a proactive *question* ("Shall I turn the tablet screen off?") open the
    mic on the device nearest the speaker it would have been spoken through, so
    the owner can actually answer it."""
    if not speaker_entity_id:
        return None
    # An assist_satellite target can answer for itself.
    if str(speaker_entity_id).startswith("assist_satellite."):
        return speaker_entity_id
    try:
        dev_id = _mp_device_id(hass, speaker_entity_id)
        if dev_id:
            for e in _entities_by_domain(hass, "assist_satellite"):
                ent = er.async_get(hass).async_get(e)
                if ent is not None and ent.device_id == dev_id:
                    return e
    except Exception:
        pass
    try:
        area = entity_area(hass, speaker_entity_id)
        if area:
            sats = satellites_in_area(hass, area)
            if sats:
                return sats[0]
    except Exception:
        pass
    return None


def speakers_in_area(hass: HomeAssistant, area_id: str) -> list[str]:
    """Audio-capable media_players in the area, for routing TTS / announcements.

    Excludes screens: any media_player with device_class 'tv', and the user's
    designated movie player (``movie_media_player``). TTS is audio and must never
    route to a television — otherwise a TV in the room picks up proactive/room
    speech (e.g. a Samsung TV in the living room getting an observer comment).
    A movie player still plays movies; it just isn't a speech target.
    """
    try:
        from . import jarvis_config
        movie = jarvis_config.get("movie_media_player", "") or ""
    except Exception:
        movie = ""
    try:
        from .entity_filter import is_excluded
    except Exception:
        is_excluded = lambda _h, _e: False
    out = []
    for e in _entities_by_domain(hass, "media_player"):
        if entity_area(hass, e) != area_id:
            continue
        if e == movie:
            continue
        if is_excluded(hass, e):
            continue
        st = hass.states.get(e)
        if st is not None and st.attributes.get("device_class") == "tv":
            continue
        out.append(e)
    return out


def _area_id_for_room(hass: HomeAssistant, room: str) -> Optional[str]:
    """Resolve a whereabouts room (a human area name, as the per-person model
    emits it — the area's lowercased name) to its area_id, matched
    case-insensitively against the HA area registry. ``None`` when no area
    matches. Never raises."""
    name = (room or "").strip().lower()
    if not name:
        return None
    try:
        from homeassistant.helpers import area_registry as ar
        for area in ar.async_get(hass).async_list_areas():
            an = getattr(area, "name", None)
            if an and an.strip().lower() == name:
                return area.id
    except Exception:
        return None
    return None


def speakers_in_room(hass: HomeAssistant, room: str) -> list[str]:
    """Audio speakers in the room named ``room`` (a human area name, matched
    case-insensitively against the HA area registry) — the bridge from the
    per-person whereabouts model, whose room is the area's lowercased name, to
    routable speakers. ``[]`` when the name matches no area (so a caller falls
    back to its house-wide target). Never raises (9.225.0)."""
    area_id = _area_id_for_room(hass, room)
    if not area_id:
        return []
    try:
        return speakers_in_area(hass, area_id)
    except Exception:
        return []


def is_satellite_status_light(hass: HomeAssistant, entity_id: str) -> bool:
    """True if ``entity_id`` is a ``light.*`` that lives on the same physical device
    as an ``assist_satellite`` — i.e. the status LED ring on a voice puck (Home
    Assistant Voice PE, an ESP32 voice box, …), not room lighting. Portable: keyed
    off the device that hosts an assist_satellite entity, never a hardcoded name, so
    JARVIS never turns its own status ring on or off as if it were a room light.
    Never raises."""
    try:
        if not str(entity_id).startswith("light."):
            return False
        ent_reg = er.async_get(hass)
        ent = ent_reg.async_get(entity_id)
        dev_id = ent.device_id if ent else None
        if not dev_id:
            return False
        for sat in _entities_by_domain(hass, "assist_satellite"):
            sent = ent_reg.async_get(sat)
            if sent is not None and sent.device_id == dev_id:
                return True
    except Exception:
        return False
    return False


def lights_in_room(hass: HomeAssistant, room: str) -> list[str]:
    """``light.*`` entities in the room named ``room`` (same area-name resolution
    as :func:`speakers_in_room`) — for presence-follow's light-follow. The status LED
    ring on a voice satellite in the room is excluded (see
    :func:`is_satellite_status_light`), so follow-you never drives JARVIS's own puck
    ring as room lighting. ``[]`` when the name matches no area or the area has no
    lights. Never raises (9.228.0)."""
    area_id = _area_id_for_room(hass, room)
    if not area_id:
        return []
    out: list[str] = []
    try:
        for e in _entities_by_domain(hass, "light"):
            if entity_area(hass, e) == area_id and not is_satellite_status_light(hass, e):
                out.append(e)
    except Exception:
        return []
    return out


def speakers_for_person(hass: HomeAssistant, person: str) -> list[str]:
    """Audio speakers in the room an identified ``person`` is currently in, per
    the fused per-person whereabouts model (face + mmWave + who-just-spoke) — for
    routing a person-directed proactive line to *where they actually are* instead
    of house-wide. ``[]`` when the ``person_whereabouts`` model is off, the person
    isn't placed in a known room, or that room has no speakers; callers then fall
    back to their usual broadcast target. Additive — it only chooses among
    speakers an announcement would already use, never actuates. Never raises
    (9.225.0 — "speak to where you are")."""
    key = (person or "").strip().lower()
    if not key:
        return []
    try:
        from . import presence
        if not presence._whereabouts_enabled():
            return []
        loc = presence.per_person_locations(hass)
        room = None
        for e in (loc.get("people") or []):
            if (e.get("name") or "").strip().lower() == key and e.get("room"):
                room = e["room"]
                break
        if not room:
            return []
        return speakers_in_room(hass, room)
    except Exception:
        return []


def _is_display_target(hass: HomeAssistant, entity_id: str, movie: str) -> bool:
    """True if this media_player is a screen (a TV or the designated movie
    player) and must never be a TTS/announcement target."""
    if not entity_id:
        return False
    if movie and entity_id == movie:
        return True
    st = hass.states.get(entity_id)
    if st is not None and st.attributes.get("device_class") == "tv":
        return True
    return False


def drop_display_targets(hass: HomeAssistant, targets, context: str = "") -> list[str]:
    """Final safety choke point: strip TVs and the designated movie player from a
    TTS target list, no matter how those targets were resolved. Every speech path
    (async_announce, the observer's raw tts.speak, proactive audio) runs its
    targets through here so a television can never be spoken to — even via a
    routing path we haven't accounted for.

    Any drop is logged at WARNING with the caller context, so an unexpected TV
    target is immediately traceable to the feature that produced it.
    """
    # Read the designated movie player from the in-memory runtime_config (seeded
    # from config.json at setup) — NOT via jarvis_config.get(), whose lazy load()
    # mutates shared module state and would perturb unrelated code/tests.
    movie = ""
    try:
        from .const import DOMAIN
        for _ed in (hass.data.get(DOMAIN) or {}).values():
            if isinstance(_ed, dict):
                rc = _ed.get("runtime_config") or {}
                mv = rc.get("movie_media_player")
                if mv:
                    movie = mv
                    break
    except Exception:
        movie = ""
    try:
        from .entity_filter import is_excluded
    except Exception:
        is_excluded = lambda _h, _e: False
    kept, dropped = [], []
    for t in list(targets or []):
        # Drop TVs / the movie player, and anything the user has excluded — the
        # latter also covers displays that don't self-report device_class 'tv'
        # (e.g. a second dlna_dmr entity for a TV that the samsungtv entity
        # already represents).
        if _is_display_target(hass, t, movie) or is_excluded(hass, t):
            dropped.append(t)
        else:
            kept.append(t)
    if dropped:
        _LOGGER.warning(
            "JARVIS: refused to send TTS to display/excluded target(s) %s (context=%s) — "
            "kept %s instead",
            dropped, context or "?", kept or "nothing",
        )
    return kept


def presence_entities_in_area(hass: HomeAssistant, area_id: str) -> list[str]:
    """All binary_sensor.*_occupancy entities (device_class='occupancy' or
    'motion' or 'presence') in the given area."""
    occupancy_classes = ("occupancy", "motion", "presence")
    all_bs = _entities_by_domain(hass, "binary_sensor")
    try:
        from .entity_filter import is_excluded as _excl
    except Exception:
        _excl = lambda _h, _e: False
    try:
        from .entity_filter import is_nonperson_object_sensor as _nonperson
    except Exception:
        _nonperson = lambda _e, _n=None: False
    out = []
    for e in all_bs:
        if _excl(hass, e):
            continue
        state = hass.states.get(e)
        if state is None:
            continue
        dc = state.attributes.get("device_class")
        if dc not in occupancy_classes:
            continue
        if _nonperson(e, state.attributes.get("friendly_name")):
            continue  # #254: a car/animal/package detector is not a human being present
        if entity_area(hass, e) == area_id:
            out.append(e)
    return out


def all_areas_with_satellite(hass: HomeAssistant) -> set[str]:
    """Areas that have at least one satellite. Used to iterate over
    'rooms JARVIS can hear from'."""
    out = set()
    for e in _entities_by_domain(hass, "assist_satellite"):
        area = entity_area(hass, e)
        if area:
            out.add(area)
    return out


def all_areas_with_presence(hass: HomeAssistant) -> set[str]:
    """Areas that have at least one occupancy/motion/presence sensor."""
    occupancy_classes = ("occupancy", "motion", "presence")
    try:
        from .entity_filter import is_excluded as _excl
    except Exception:
        _excl = lambda _h, _e: False
    try:
        from .entity_filter import is_nonperson_object_sensor as _nonperson
    except Exception:
        _nonperson = lambda _e, _n=None: False
    out = set()
    for s in hass.states.async_all("binary_sensor"):
        if _excl(hass, s.entity_id):
            continue
        dc = s.attributes.get("device_class")
        if dc not in occupancy_classes:
            continue
        if _nonperson(s.entity_id, s.attributes.get("friendly_name")):
            continue  # #254: a car/animal/package detector is not a human being present
        area = entity_area(hass, s.entity_id)
        if area:
            out.add(area)
    return out


# ─── Presence / occupancy state ──────────────────────────────────────────────

def is_area_occupied(hass: HomeAssistant, area_id: str) -> bool:
    """Any presence sensor in this area currently reporting 'on'?"""
    for e in presence_entities_in_area(hass, area_id):
        state = hass.states.get(e)
        if state is None:
            continue
        if str(state.state).lower() in ("on", "home", "detected", "true", "occupied"):
            return True
    return False


def currently_occupied_areas(hass: HomeAssistant) -> list[str]:
    """All areas with at least one 'on' presence sensor right now."""
    return [
        area for area in all_areas_with_presence(hass)
        if is_area_occupied(hass, area)
    ]


def anyone_home(hass: HomeAssistant) -> bool:
    """True if anyone appears to be home: any occupancy/motion/presence sensor on
    ANYWHERE (area assignment is not required — a motion sensor with no area still
    proves presence), or any person/device_tracker reading 'home'. Guides the
    'while no one is home' announcement clause and medium/high fallback routing."""
    occ_classes = ("occupancy", "motion", "presence")
    on_states = ("on", "home", "detected", "true", "occupied")
    try:
        from .entity_filter import is_nonperson_object_sensor as _nonperson
    except Exception:
        _nonperson = lambda _e, _n=None: False
    for s in hass.states.async_all("binary_sensor"):
        if (s.attributes.get("device_class") in occ_classes
                and str(s.state).lower() in on_states
                # #254: a parked car / passing animal is not a human being home
                and not _nonperson(s.entity_id, s.attributes.get("friendly_name"))):
            return True
    for s in hass.states.async_all("person"):
        if str(s.state).lower() == "home":
            return True
    for s in hass.states.async_all("device_tracker"):
        if str(s.state).lower() == "home":
            return True
    # A user-bound "presence = home" entity (panel: Presence & Sleep) that is
    # definitively on also means someone is home. Additive, fail-safe, no-op when
    # unconfigured.
    try:
        from . import presence as _presence
        if _presence.home_binding_on(hass):
            return True
    except Exception:
        pass
    return False


# ─── Routing: reply (direct speech) ──────────────────────────────────────────

# Integration platforms we prefer for replies — these are "real" speakers
# (Google Home, Nest, Chromecast, Alexa, Sonos) as opposed to the ESP32
# satellite's built-in media_player. Ordering matters — earlier = higher priority.
PREFERRED_SPEAKER_PLATFORMS = (
    "cast",            # Google Home / Chromecast / Nest Audio
    "google_assistant_sdk",
    "nest",
    "sonos",
    "alexa_media",
    "spotify",
    "squeezebox",
    "dlna_dmr",
)


def _satellite_device_ids_in_area(hass: HomeAssistant, area_id: str) -> set[str]:
    """
    Return the set of device_ids for all assist_satellite entities in this area.

    Used to identify media_player entities that belong to the same physical
    device as a satellite (e.g. the ESP32-S3-BOX-3's built-in speaker exposed
    as `media_player.jarvis_speaker`). We want to EXCLUDE those from reply
    routing because they're tinny — we want the Google Home in the room.
    """
    device_ids: set[str] = set()
    try:
        ent_reg = er.async_get(hass)
        for sat_id in satellites_in_area(hass, area_id):
            ent = ent_reg.async_get(sat_id)
            if ent and ent.device_id:
                device_ids.add(ent.device_id)
    except Exception as exc:
        _LOGGER.debug("_satellite_device_ids_in_area failed: %s", exc)
    return device_ids


def _mp_platform(hass: HomeAssistant, mp_entity_id: str) -> str:
    """Return the integration platform name for a media_player ('cast', etc.)."""
    try:
        ent_reg = er.async_get(hass)
        ent = ent_reg.async_get(mp_entity_id)
        if ent:
            return (ent.platform or "").lower()
    except Exception:
        pass
    return ""


def _mp_device_id(hass: HomeAssistant, mp_entity_id: str) -> Optional[str]:
    """Return the device_id for a media_player entity."""
    try:
        ent_reg = er.async_get(hass)
        ent = ent_reg.async_get(mp_entity_id)
        if ent:
            return ent.device_id
    except Exception:
        pass
    return None


def reply_target(
    hass: HomeAssistant,
    *,
    satellite_entity_id: Optional[str] = None,
    device_id: Optional[str] = None,
    satellite_pairings: Optional[dict[str, str]] = None,
) -> Optional[str]:
    """
    Pick ONE speaker for a direct reply.

    Priority (v5.7+):
      0. Explicit satellite_pairings override from panel Settings (if set).
      1. A real speaker in the same area as the satellite — Google/Nest/Sonos
         preferred over unknown platforms.
      2. Any other media_player in the area that is NOT the satellite's own
         built-in speaker (same device_id).
      3. The satellite itself (its built-in speaker) if nothing else available.
      4. None — caller should handle silence.

    Takes either a satellite entity_id (preferred) or device_id.
    satellite_pairings is {satellite_entity_id: media_player_entity_id}.
    """
    sat_entity = satellite_entity_id
    sat_area = None

    if satellite_entity_id:
        sat_area = entity_area(hass, satellite_entity_id)
    elif device_id:
        try:
            dev_reg = dr.async_get(hass)
            dev = dev_reg.async_get(device_id)
            if dev:
                sat_area = dev.area_id
            # Resolve the satellite entity_id from device_id for pairing lookup
            ent_reg = er.async_get(hass)
            for ent in ent_reg.entities.values():
                if ent.device_id == device_id and ent.domain == "assist_satellite":
                    sat_entity = ent.entity_id
                    break
        except Exception as exc:
            _LOGGER.debug("device_id->area lookup failed: %s", exc)

    # ── Priority 0: explicit panel pairing ────────────────────────────────
    _LOGGER.debug(
        "reply_target ENTRY: sat_entity=%s, device_id=%s, sat_area=%s, "
        "pairings=%s",
        sat_entity, device_id, sat_area,
        list(satellite_pairings.keys()) if satellite_pairings else None,
    )
    if satellite_pairings and sat_entity and sat_entity in satellite_pairings:
        paired = satellite_pairings[sat_entity]
        if paired and hass.states.get(paired):
            _LOGGER.debug(
                "reply_target: using panel pairing %s → %s",
                sat_entity, paired,
            )
            return paired
        _LOGGER.debug(
            "reply_target: panel pairing %s → %s but entity unavailable, "
            "falling through to area registry",
            sat_entity, paired,
        )

    if not sat_area:
        _LOGGER.debug("reply_target: could not resolve satellite area")
        return satellite_entity_id  # fall back: speak through satellite itself

    all_mps = speakers_in_area(hass, sat_area)
    if not all_mps:
        _LOGGER.debug(
            "reply_target: no media_player in area '%s', replying through satellite",
            sat_area,
        )
        return satellite_entity_id

    # Exclude satellite-bound media_players (ESP32 built-in speakers)
    sat_device_ids = _satellite_device_ids_in_area(hass, sat_area)
    real_mps = []
    for mp in all_mps:
        if mp.startswith("assist_satellite."):
            continue
        mp_dev = _mp_device_id(hass, mp)
        if mp_dev and mp_dev in sat_device_ids:
            _LOGGER.debug(
                "reply_target: skipping %s (shares device_id with satellite)",
                mp,
            )
            continue
        real_mps.append(mp)

    if not real_mps:
        _LOGGER.debug(
            "reply_target: area '%s' has only satellite-bound speakers, falling back",
            sat_area,
        )
        return satellite_entity_id

    # Prefer known-good speaker platforms (Cast/Nest/Sonos/etc.) in order
    for preferred_platform in PREFERRED_SPEAKER_PLATFORMS:
        for mp in real_mps:
            if _mp_platform(hass, mp) == preferred_platform:
                _LOGGER.debug(
                    "reply_target: chose %s (platform=%s) in area '%s'",
                    mp, preferred_platform, sat_area,
                )
                return mp

    # No preferred platform matched — return any real media_player
    _LOGGER.debug(
        "reply_target: no preferred-platform speaker, using %s in area '%s'",
        real_mps[0], sat_area,
    )
    return real_mps[0]


def reply_targets(
    hass: HomeAssistant,
    *,
    device_id: Optional[str] = None,
    voice_satellites: Optional[list] = None,       # deprecated, ignored
    reply_speakers: Optional[list] = None,          # deprecated, ignored
    broadcast_speakers: Optional[list] = None,      # deprecated, ignored
    legacy_cast_speakers: Optional[list] = None,    # deprecated, ignored
    room_routing: bool = True,                       # deprecated, always on in v5.3
    satellite_pairings: Optional[dict[str, str]] = None,
) -> list[str]:
    """
    v5.2 backward-compatibility shim — callers passed flat entity lists.

    v5.3 ignores the flat lists and uses HA's area registry. Returns a
    single-item list for consistency with the old signature.

    If device_id is provided, looks up the satellite/speaker in the device's
    area. Otherwise falls back to broadcast targets.
    """
    target = reply_target(
        hass, device_id=device_id, satellite_pairings=satellite_pairings,
    ) if device_id else None
    return [target] if target else broadcast_target(hass)


# ─── Routing: observer mode (proactive) ──────────────────────────────────────

def observer_speak_target(
    hass: HomeAssistant,
    *,
    urgency: str,
    broadcast_group: Optional[str] = None,
    announcement_speakers: Optional[list[str]] = None,
    is_sleeping: bool = False,
) -> tuple[list[str], str]:
    """
    Decide where to speak for an observer-mode announcement.

    Returns (targets, mode) where:
      - targets is a list of media_player entity_ids (may be empty)
      - mode is one of: "local", "broadcast", "notify_only", "suppressed"

    Caller uses `mode` to decide whether to also send a phone notification
    ("notify_only" means audio is suppressed, only the notification fires).

    announcement_speakers: explicit list from the panel Settings toggle.
    When set and non-empty, this overrides broadcast_group for broadcast-mode
    announcements (but NOT for local/room routing).

    Rules:
      CRITICAL: always broadcast (announcement_speakers > broadcast_group > all speakers); overrides sleep
      HIGH:     sleeping → notify only; awake+home → broadcast; away → notify
      MEDIUM:   sleeping → suppressed; present in room → room speaker;
                home but no room presence → broadcast; away → notify
      LOW:      sleeping → suppressed; present in room → room speaker;
                otherwise suppressed (queued — don't interrupt from elsewhere)

    Notifications-only (#181): when the user sets ``announce_notify_only``,
    JARVIS never speaks a proactive announcement on any speaker — every urgency,
    including critical, routes to ``notify_only`` so it arrives as a phone/text
    notification instead. This is the "mute all speakers, text only" switch for
    people who don't want unsolicited speaker interruptions.
    """
    try:
        from . import jarvis_config
        if jarvis_config.get("announce_notify_only", False):
            return ([], "notify_only")
    except Exception:
        pass

    def _broadcast_speakers() -> list[str]:
        """Resolve broadcast speakers: panel toggles > broadcast_group > all."""
        if announcement_speakers:
            # Validate they still exist in HA
            valid = [s for s in announcement_speakers if hass.states.get(s)]
            if valid:
                return valid
        if broadcast_group:
            if hass.states.get(broadcast_group):
                return [broadcast_group]
        # Silent until configured — never fall back to every speaker in the house
        # (v7.83.0). A fresh install with nothing selected stays quiet rather
        # than broadcasting to all devices, including TVs.
        return []

    # ─── CRITICAL ────────────────────────────────────────────────────────────
    if urgency == "critical":
        speakers = _broadcast_speakers()
        return (speakers, "broadcast") if speakers else ([], "notify_only")

    home = anyone_home(hass)

    # ─── HIGH ────────────────────────────────────────────────────────────────
    if urgency == "high":
        if is_sleeping or not home:
            return ([], "notify_only")
        speakers = _broadcast_speakers()
        if speakers:
            return (speakers, "broadcast")
        # no broadcast speakers at all: fall back to room speaker if possible
        occupied = currently_occupied_areas(hass)
        targets = []
        for area in occupied:
            for spk in speakers_in_area(hass, area):
                if not spk.startswith("assist_satellite."):
                    targets.append(spk)
        return (targets, "broadcast") if targets else ([], "notify_only")

    # ─── MEDIUM ──────────────────────────────────────────────────────────────
    if urgency == "medium":
        if is_sleeping:
            return ([], "suppressed")
        if not home:
            return ([], "notify_only")
        occupied = currently_occupied_areas(hass)
        if occupied:
            # Speak in the first occupied area with a speaker
            for area in occupied:
                speakers = [
                    s for s in speakers_in_area(hass, area)
                    if not s.startswith("assist_satellite.")
                ]
                if speakers:
                    return ([speakers[0]], "local")
        # Home but no room-level presence (could be shared state / person sensor)
        speakers = _broadcast_speakers()
        if speakers:
            return (speakers, "broadcast")
        return ([], "notify_only")

    # ─── LOW ─────────────────────────────────────────────────────────────────
    if urgency == "low":
        if is_sleeping:
            return ([], "suppressed")
        occupied = currently_occupied_areas(hass)
        if not occupied:
            return ([], "suppressed")
        for area in occupied:
            speakers = [
                s for s in speakers_in_area(hass, area)
                if not s.startswith("assist_satellite.")
            ]
            if speakers:
                return ([speakers[0]], "local")
        return ([], "suppressed")

    return ([], "suppressed")


# ─── Routing: broadcast (briefing / sentinel / doorbell) ─────────────────────

def broadcast_target(
    hass: HomeAssistant,
    *,
    broadcast_group: Optional[str] = None,
    announcement_speakers: Optional[list] = None,
) -> list[str]:
    """
    Pick speakers for explicit broadcast announcements (briefing, sentinel alert,
    doorbell, face recognition). These are always to-everyone, not room-routed.

    Priority:
      1. Configured announcement_speakers (the panel selection), validated present
      2. Configured broadcast_group entity (single entity, typically a Cast group)
      3. Empty list — SILENT.

    Silent-until-configured (v7.83.0): with neither announcement_speakers nor a
    broadcast_group set, this returns [] rather than every media player in the
    house. A fresh install must never blast all speakers (and every TV) on the
    first announcement — the user chooses their announcement speakers in
    Settings first. Broadcasting to all was the cause of the first-launch
    "it played on all 17 devices with no cancel" reports.
    """
    spk = announcement_speakers
    if isinstance(spk, str):
        try:
            import json as _json
            spk = _json.loads(spk)
        except Exception:
            spk = [s.strip() for s in spk.split(",") if s.strip()]
    if isinstance(spk, (list, tuple)):
        valid = [s for s in spk if s and hass.states.get(s) is not None]
        if valid:
            return valid

    if broadcast_group:
        state = hass.states.get(broadcast_group)
        if state is not None:
            return [broadcast_group]

    # Silent until the user configures announcement speakers / a broadcast group.
    return []


def announcement_targets(hass: HomeAssistant) -> tuple[list[str], Optional[str]]:
    """``(speakers, tts_entity)`` for a house-wide spoken announcement, resolved
    from ``hass`` alone — for callers that hold no config entry (the relay /
    "Say Something" tool and the notify queue).

    Speakers mirror :func:`broadcast_target` and the proactive/sentinel paths:
    the panel's live ``announcement_speakers`` first, else the configured
    ``broadcast_group`` (silent-until-configured; ``assist_satellite`` entities
    are ears, never output, so they are dropped). ``tts_entity`` is the
    configured regular engine, auto-discovered when left on ``auto``.

    Either part may be empty/None when nothing is configured — the caller MUST
    check both before speaking, so a missing engine or speaker never becomes a
    false "spoken" with no audio (#595: ``broadcast_target(hass)`` was called
    with no arguments and ``async_announce`` with ``tts_entity=None``, which
    returns False immediately — relay/notify ignored that and reported success).
    """
    from . import jarvis_config
    from .const import (CONF_BROADCAST_GROUP, CONF_TTS_ENGINE,
                        DEFAULT_TTS_ENGINE, DOMAIN)
    from .tts_helper import resolve_tts_entity

    speakers: list[str] = []
    # Panel-live announcement_speakers (written by the panel for no-reload changes).
    for data in hass.data.get(DOMAIN, {}).values():
        rc = data.get("runtime_config", {}) if isinstance(data, dict) else {}
        spk = rc.get("announcement_speakers") if isinstance(rc, dict) else None
        if spk:
            valid = [s for s in spk if hass.states.get(s)]
            if valid:
                speakers = valid
                break

    group = ""
    tts_cfg = DEFAULT_TTS_ENGINE
    for entry in hass.config_entries.async_entries(DOMAIN):
        group = group or (jarvis_config.runtime_get(
            hass, entry, CONF_BROADCAST_GROUP, "") or "")
        tts_cfg = jarvis_config.runtime_get(
            hass, entry, CONF_TTS_ENGINE, tts_cfg) or tts_cfg

    if not speakers:
        speakers = broadcast_target(hass, broadcast_group=group or None)
    speakers = [s for s in speakers if not str(s).startswith("assist_satellite.")]
    return speakers, resolve_tts_entity(hass, tts_cfg)


# ─── Bedroom / sleep detection helpers ───────────────────────────────────────

def is_any_bedroom_occupied(
    hass: HomeAssistant, bedroom_area_ids: Iterable[str]
) -> tuple[bool, Optional[str]]:
    """
    Return (occupied, area_id) — True + the area_id of the first bedroom
    currently reporting occupancy, or (False, None).
    """
    for area_id in bedroom_area_ids:
        if is_area_occupied(hass, area_id):
            return True, area_id
    return False, None


def get_bedroom_presence_entities(
    hass: HomeAssistant, bedroom_area_ids: Iterable[str]
) -> list[str]:
    """All occupancy sensors in any bedroom area."""
    out = []
    for area_id in bedroom_area_ids:
        out.extend(presence_entities_in_area(hass, area_id))
    return out
