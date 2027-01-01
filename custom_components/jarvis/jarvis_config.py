"""
JARVIS — Centralized Configuration.

Single source of truth for all JARVIS settings EXCEPT credentials — API keys
live only in secrets.yaml (see ha_secrets.py); set()/set_many()/init_from_entry()
refuse to store them here, so config.json can never hold a plaintext key again.

Config file: /config/jarvis/config.json

Lifecycle (v6.45.0 — config-entry-only, no add-on):
  1. Integration loads → reads config.json
  2. Panel / Configure-dialog changes → written to config.json + in-memory cache
  3. Restart → config.json persists, in-memory reloads from it

All modules should import and use `get()` and `set()` from this module
instead of reading from entry.options or hass.data directly.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Optional

from .paths import config_path

_LOGGER = logging.getLogger(__name__)

CONFIG_PATH = config_path("jarvis", "config.json")
_lock = threading.Lock()
_cache: dict = {}
_loaded = False
_entry_credential_fallback: dict[str, str] = {}
# v6.48.0 hardening: set when a hand-edited config.json couldn't be used
# (invalid JSON, or valid JSON whose top level isn't an object). The bad
# file is sidelined — never deleted — and defaults take over, so a typo in
# the file can no longer kill integration setup (which killed the panel).
last_load_error: Optional[str] = None


def set_config_path(path: str | Path) -> None:
    """Point the runtime config store at Home Assistant's active config dir."""
    global CONFIG_PATH, _loaded
    new_path = Path(path)
    if new_path != CONFIG_PATH:
        CONFIG_PATH = new_path
        _loaded = False


def _ensure_dir():
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)


def _sideline_corrupt(reason: str) -> None:
    """Move the unusable config aside (preserving the user's edits for
    recovery) and record why. Best-effort — failure to move must not stop
    startup either."""
    global last_load_error
    import time as _t
    dest = CONFIG_PATH.with_name(
        CONFIG_PATH.name + f".corrupt-{int(_t.time())}")
    try:
        CONFIG_PATH.rename(dest)
        last_load_error = f"{reason} — file preserved at {dest.name}"
    except Exception:
        last_load_error = f"{reason} — could not sideline file"
    _LOGGER.error(
        "JARVIS config.json unusable (%s). Starting with defaults; "
        "your file was kept for recovery. Fix the JSON and settings return.",
        last_load_error,
    )


def load() -> dict:
    """Load config from disk into cache. A file that can't be parsed, or
    parses to something that isn't a JSON object, is sidelined instead of
    crashing setup (v6.48.0 — a hand-edited config took the panel down)."""
    global _cache, _loaded, last_load_error
    _ensure_dir()
    with _lock:
        last_load_error = None
        try:
            if CONFIG_PATH.exists():
                with open(CONFIG_PATH) as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    _cache = data
                else:
                    _cache = {}
                    _sideline_corrupt(
                        f"top level is {type(data).__name__}, expected object")
            else:
                _cache = {}
            _loaded = True
            _LOGGER.info(
                "JARVIS config loaded: %d keys from %s",
                len(_cache), CONFIG_PATH,
            )
        except json.JSONDecodeError as exc:
            _cache = {}
            _loaded = True
            _sideline_corrupt(f"invalid JSON: {exc}")
        except Exception as exc:
            _LOGGER.warning("JARVIS config load error: %s", exc)
            _cache = {}
            _loaded = True
    return dict(_cache)


def _cache_dict() -> dict:
    """Belt-and-braces: the cache is ALWAYS a dict at point of use, even if
    something replaced it at runtime."""
    global _cache
    if not isinstance(_cache, dict):
        _LOGGER.error("JARVIS config cache was %s — resetting to {}",
                      type(_cache).__name__)
        _cache = {}
    return _cache


def save() -> None:
    """Persist current cache to disk."""
    _ensure_dir()
    with _lock:
        try:
            # Write atomically via temp file
            tmp = CONFIG_PATH.with_suffix(".tmp")
            with open(tmp, "w") as f:
                json.dump(_cache, f, indent=2, default=str)
            tmp.replace(CONFIG_PATH)
        except Exception as exc:
            _LOGGER.warning("JARVIS config save error: %s", exc)


def get(key: str, default: Any = None) -> Any:
    """Read a config value. Loads from disk on first access."""
    global _loaded
    if not _loaded:
        load()
    with _lock:
        return _cache_dict().get(key, default)


def get_all() -> dict:
    """Return a copy of the entire config."""
    global _loaded
    if not _loaded:
        load()
    with _lock:
        return dict(_cache_dict())


def get_entry_credential_fallback(provider: str) -> str:
    """Return a legacy entry credential kept in memory until migration succeeds."""
    return _entry_credential_fallback.get(provider, "")


# Keys where an explicit empty string is a meaningful, intentional clear (the
# user blanked an optional field in the panel) rather than "unset". For these a
# stored "" wins over a stale value carried on the config entry, so clearing the
# field in the panel persists the same way as clearing it in the HA options flow.
# Every other key keeps the guard that a blank panel field must not clobber a
# real value/credential on the entry. See issue #822. Extend deliberately — only
# add a key here if blanking it in the panel is genuinely meant to reset it.
CLEARABLE_KEYS = frozenset({"directive", "voice_recognition_source", "driving_car_sensor"})


def _is_meaningful(key: str, value) -> bool:
    """Whether ``value`` should be used as ``key``'s value during config merges.

    ``None`` is always treated as unset. An empty string counts as a real value
    only for :data:`CLEARABLE_KEYS` (an intentional clear); for every other key a
    blank is skipped so it can't wipe a value carried on the entry. Non-string
    falsey values (``False``, ``0``) are always meaningful.
    """
    if value is None:
        return False
    if value == "" and key not in CLEARABLE_KEYS:
        return False
    return True


def effective_config(entry=None) -> dict:
    """The single source of truth for runtime config (v6.82.0).

    Merges the HA config entry (data, then options) with the panel config
    (config.json), letting the panel win — but only where the panel sets a
    meaningful (non-empty) value, so a blank panel field can't wipe a real
    credential carried on the entry. Use this for ALL provider/model/key
    resolution (boot client, conversation, agent, observer) so no two code
    paths can disagree about which LLM to run.

    Blocking on first access (loads config.json); from async code call via the
    executor: await hass.async_add_executor_job(jarvis_config.effective_config, entry)
    Tolerates entry=None (returns just the panel config).
    """
    cfg = get_all()
    merged: dict = {}
    if entry is not None:
        merged.update(dict(getattr(entry, "data", None) or {}))
        merged.update(dict(getattr(entry, "options", None) or {}))
    for k, v in cfg.items():
        if not _is_meaningful(k, v):
            continue      # a blank panel value must not clobber the entry,
                          # unless the key is explicitly clearable (issue #822)
        merged[k] = v
    # Credentials live in secrets.yaml and win over config/entry (v6.83.0).
    from . import ha_secrets
    return ha_secrets.overlay_credentials(merged)


def effective_config_with_runtime(entry=None, runtime_config: dict | None = None) -> dict:
    """:func:`effective_config` with live panel ``runtime_config`` overlaid.

    ``runtime_config`` (held in ``hass.data`` and written by the panel for
    no-reload changes) carries the freshest values; this returns the full merged
    view a subsystem should act on. Use it anywhere a subsystem is (re)started
    from the current config — a panel install has empty entry.data/options, so
    building config from the entry alone would drop every config.json setting.
    Blocking (loads config.json); from async code call via the executor.
    """
    cfg = effective_config(entry)
    if runtime_config:
        for k, v in runtime_config.items():
            if _is_meaningful(k, v):
                cfg[k] = v
    return cfg


def runtime_get(hass, entry, key: str, default=None):
    """Fast, single-key config read matching :func:`effective_config` precedence,
    for hot paths that can't afford the blocking full merge on every read:
    runtime_config (panel-live) → config.json → entry.options → entry.data →
    default. In-memory after boot.

    Use this instead of reading ``entry.options``/``entry.data`` directly — on a
    panel-configured install those are empty, so a direct read silently returns
    the default for anything set via the panel or config.json (the recurring
    divergence class behind several past bugs). Never raises.
    """
    # runtime_config — the panel's live, no-reload values.
    try:
        from .const import DOMAIN
        if hass is not None and entry is not None:
            data = hass.data.get(DOMAIN, {}).get(getattr(entry, "entry_id", None), {})
            rc = data.get("runtime_config", {}) if isinstance(data, dict) else {}
            if key in rc and _is_meaningful(key, rc[key]):
                return rc[key]
    except Exception:
        pass
    # config.json — the persisted panel config (wins over the entry, per
    # effective_config); cached in-memory after boot.
    try:
        v = get(key, None)
        if _is_meaningful(key, v):
            return v
    except Exception:
        pass
    # entry options/data — authoritative on a YAML install, empty on a panel one.
    if entry is not None:
        opts = getattr(entry, "options", None) or {}
        if key in opts:
            return opts[key]
        data_ = getattr(entry, "data", None) or {}
        if key in data_:
            return data_[key]
    return default


def _drop_credentials(updates: dict) -> dict:
    """Strip any credential key (const.PROVIDER_API_KEY_FIELDS / legacy names) —
    those live only in secrets.yaml now, never in config.json. Guards against a
    future call site accidentally re-introducing the old plaintext leak."""
    from . import ha_secrets
    dropped = [k for k in updates if k in ha_secrets.CREDENTIAL_KEYS]
    if dropped:
        _LOGGER.warning(
            "JARVIS config: refusing to store credential key(s) %s in config.json "
            "— use ha_secrets.set_provider_key_sync instead", dropped)
    return {k: v for k, v in updates.items() if k not in ha_secrets.CREDENTIAL_KEYS}


def set(key: str, value: Any) -> None:
    """Set a config value and persist to disk."""
    global _loaded
    if not _loaded:
        load()
    if not _drop_credentials({key: value}):
        return
    with _lock:
        _cache_dict()[key] = value
    save()
    _LOGGER.debug("JARVIS config set: %s = %s", key, str(value)[:100])


def set_many(updates: dict) -> None:
    """Set multiple config values and persist."""
    global _loaded
    if not _loaded:
        load()
    updates = _drop_credentials(updates)
    if not updates:
        return
    with _lock:
        _cache_dict().update(updates)
    save()
    _LOGGER.debug("JARVIS config set_many: %d keys", len(updates))


def delete(key: str) -> None:
    """Remove a config key."""
    global _loaded
    if not _loaded:
        load()
    with _lock:
        _cache_dict().pop(key, None)
    save()


def init_from_addon(addon_options: dict) -> None:
    """
    Called by bootstrap/run.sh on addon startup.
    Writes addon options to config.json, but only for keys that
    aren't already set (preserves panel overrides).
    """
    global _loaded
    if not _loaded:
        load()

    updated = 0
    from . import ha_secrets
    with _lock:
        for key, value in addon_options.items():
            if key in ha_secrets.CREDENTIAL_KEYS:
                if value:
                    ha_secrets.set_secret_sync(ha_secrets.secret_key_for(key), value)
                continue
            if key not in _cache_dict():
                _cache_dict()[key] = value
                updated += 1

    if updated:
        save()
        _LOGGER.info(
            "JARVIS config: merged %d addon options (preserved %d panel overrides)",
            updated, len(addon_options) - updated,
        )


def init_from_entry(entry_data: dict, entry_options: dict) -> None:
    """
    Called when the HA integration loads. Backfills any settings
    from the entry that aren't in config.json yet.
    """
    global _loaded, _entry_credential_fallback
    if not _loaded:
        load()

    from . import ha_secrets
    from .const import CONF_API_KEY, PROVIDER_API_KEY_FIELDS

    merged = dict(entry_data or {})
    for key, value in dict(entry_options or {}).items():
        if key not in ha_secrets.CREDENTIAL_KEYS or value not in (None, ""):
            merged[key] = value
    provider = merged.get("llm_provider", "groq")
    credential_providers = {
        field: provider_name
        for provider_name, field in PROVIDER_API_KEY_FIELDS.items()
        if field
    }
    credential_providers["groq_api_key"] = "groq"
    updated = 0
    with _lock:
        for key, value in merged.items():
            if key in ha_secrets.CREDENTIAL_KEYS:
                if value:
                    fallback_provider = (
                        provider if key == CONF_API_KEY else credential_providers.get(key)
                    )
                    if fallback_provider:
                        _entry_credential_fallback[fallback_provider] = str(value)
                continue   # secrets.yaml only — never backfilled into config.json
            if key not in _cache_dict() and value:
                _cache_dict()[key] = value
                updated += 1

    if updated:
        save()
        _LOGGER.debug(
            "JARVIS config: backfilled %d keys from integration entry",
            updated,
        )
