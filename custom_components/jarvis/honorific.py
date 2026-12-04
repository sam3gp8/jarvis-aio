"""#597: per-person, presence-aware honorific resolution.

The form of address JARVIS uses in spoken replies, briefings and proactive audio
was a single global string (``honorific``, default "sir"). This resolves it per
person from presence: when a mapped resident is the only one home, JARVIS
addresses them with their mapped honorific; otherwise it uses the global value.

Fail-soft by design — any lookup problem falls back to the global honorific, so
existing installs with no mapping configured behave byte-for-byte as before. An
explicitly-blank global honorific (the owner opted out of any form of address)
is preserved: it is only overridden when a per-person mapping actually applies.
"""
from __future__ import annotations

import json
import logging
from typing import Optional

try:
    from .const import CONF_HONORIFIC, DEFAULT_HONORIFIC
except Exception:  # a minimal/stubbed const in some test contexts — use the canon
    CONF_HONORIFIC = "honorific"
    DEFAULT_HONORIFIC = "sir"

_LOGGER = logging.getLogger(__name__)

CONF_HONORIFIC_BY_PERSON = "honorific_by_person"
CONF_HONORIFIC_REQUIRE_SOLE = "honorific_require_sole_occupant"


def _cfg(hass, entry, key, default):
    """Read a config key with the callers' precedence (panel-live → config.json →
    entry), tolerating a missing entry (proactive paths pass hass only)."""
    try:
        from . import jarvis_config
        if entry is not None:
            return jarvis_config.runtime_get(hass, entry, key, default)
        return jarvis_config.get(key, default)
    except Exception:
        return default


def _mapping(hass, entry) -> dict:
    """The ``honorific_by_person`` map as {person_entity: honorific}, normalised.

    Accepts a dict or a JSON string (the panel stores the parsed object, but be
    forgiving). Drops blank keys/values so a half-filled map can't match.
    """
    raw = _cfg(hass, entry, CONF_HONORIFIC_BY_PERSON, {}) or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in raw.items():
        ks = str(k).strip()
        vs = str(v).strip() if v is not None else ""
        if ks and vs:
            out[ks] = vs
    return out


def resolve(hass, entry=None, *, base: Optional[str] = None) -> str:
    """Resolve the honorific to use for whoever is being addressed right now.

    ``base`` is the caller's already-resolved global honorific; when omitted it is
    read with the same precedence the callers use. A configured
    ``honorific_by_person`` mapping is applied only when a mapped resident is home
    and — by default (``honorific_require_sole_occupant``) — is the sole occupant.
    Never raises; on any problem returns the global honorific.
    """
    glob = base if base is not None else _cfg(hass, entry, CONF_HONORIFIC, DEFAULT_HONORIFIC)
    try:
        mapping = _mapping(hass, entry)
        if not mapping or hass is None:
            return glob
        _rs = _cfg(hass, entry, CONF_HONORIFIC_REQUIRE_SOLE, True)
        # Default True; the panel stores a real bool, but tolerate a hand-edited
        # string ("false"/"0"/"no"/"off") in config.json / YAML.
        require_sole = (_rs.strip().lower() not in ("false", "0", "no", "off")
                        if isinstance(_rs, str) else bool(_rs))
        home = [getattr(s, "entity_id", None) for s in (hass.states.async_all("person") or [])
                if getattr(s, "state", None) == "home"]
        home = [e for e in home if e]
        if require_sole:
            # Apply a mapping only when exactly one resident is home and they're
            # mapped — matching "address them when they're the only one here".
            if len(home) == 1 and home[0] in mapping:
                return mapping[home[0]]
            return glob
        # Relaxed: a single mapped resident at home wins; any ambiguity (several
        # mapped people home, or none) falls back to the global value.
        mapped_home = [e for e in home if e in mapping]
        if len(mapped_home) == 1:
            return mapping[mapped_home[0]]
        return glob
    except Exception as exc:
        _LOGGER.debug("honorific.resolve failed (%s); using global honorific", exc)
        return glob
