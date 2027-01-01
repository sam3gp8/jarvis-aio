"""
JARVIS Panel Registration (v5.7.00).

Registers the JARVIS custom panel with HA's frontend. Called from
async_setup_entry. Idempotent — safe to call repeatedly on entry reload.

Session 1: static asset serving + panel_custom registration.
Session 2+: WebSocket API for live data.
"""
from __future__ import annotations

import logging
import os
from typing import Final

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

PANEL_URL_PATH:       Final = "jarvis"
PANEL_TITLE:          Final = "JARVIS"
PANEL_ICON:           Final = "mdi:robot-outline"
PANEL_WEBCOMPONENT:   Final = "jarvis-panel"
PANEL_STATIC_URL:     Final = "/jarvis_panel_static"
PANEL_JS_FILENAME:    Final = "jarvis-panel.js"

# Command Center — the operational HUD (separate sidebar entry, same static dir)
CMD_URL_PATH:         Final = "jarvis-command"
CMD_TITLE:            Final = "Command Center"
CMD_ICON:             Final = "mdi:hexagon-multiple-outline"
CMD_WEBCOMPONENT:     Final = "jarvis-command"
CMD_JS_FILENAME:      Final = "jarvis-command.js"

# Kiosk — full-screen wall-tablet view. Hidden from the sidebar (no title /
# icon); opened from the panel's KIOSK button or by visiting /jarvis-kiosk.
KIOSK_URL_PATH:       Final = "jarvis-kiosk"
KIOSK_WEBCOMPONENT:   Final = "jarvis-kiosk"
KIOSK_JS_FILENAME:    Final = "jarvis-kiosk.js"


def _remove_panel_if_present(hass: HomeAssistant, url_path: str) -> None:
    """Remove a frontend panel only when it is actually registered.

    HA's ``frontend.async_remove_panel`` logs a ``Removing unknown panel``
    warning (and returns) when asked to remove a panel that was never
    registered — the surrounding ``try/except`` can't suppress it because
    nothing is raised. On first boot / entry reload the JARVIS panels aren't
    registered yet, so an unconditional removal is pure log noise (issue #78).
    Guard on the registered-panel state instead."""
    panels = hass.data.get(getattr(frontend, "DATA_PANELS", "frontend_panels")) or {}
    if url_path not in panels:
        return
    try:
        frontend.async_remove_panel(hass, url_path)
    except Exception:  # noqa: BLE001 — removal is best-effort
        pass


def _hash_file(path: str) -> str:
    """Content hash for cache-busting; mtime/time fallback if unreadable."""
    try:
        import hashlib
        with open(path, "rb") as f:
            # Not a security hash — a cache-busting fingerprint of a static asset.
            return hashlib.sha1(f.read(), usedforsecurity=False).hexdigest()[:10]
    except Exception:
        try:
            return str(int(os.path.getmtime(path)))
        except Exception:
            import time
            return str(int(time.time()))


async def _register_one(
    hass: HomeAssistant, panel_dir: str, *,
    webcomponent: str, url_path: str, title: str | None, icon: str | None,
    js_filename: str, config: dict | None = None,
) -> str | None:
    """Register a single custom panel served from the shared static dir.

    ``title=None`` hides the panel from the sidebar (still reachable by URL).
    Returns the cache-busted module URL on success, ``None`` on failure."""
    js_path = os.path.join(panel_dir, js_filename)
    if not os.path.isfile(js_path):
        _LOGGER.error("JARVIS panel: JS file not found at %s", js_path)
        return None
    file_hash = await hass.async_add_executor_job(_hash_file, js_path)
    module_url = f"{PANEL_STATIC_URL}/{js_filename}?v={file_hash}"
    _remove_panel_if_present(hass, url_path)
    kwargs = {}
    if config is not None:
        kwargs["config"] = config
    try:
        await panel_custom.async_register_panel(
            hass,
            webcomponent_name=webcomponent,
            frontend_url_path=url_path,
            sidebar_title=title,
            sidebar_icon=icon,
            module_url=module_url,
            embed_iframe=False,
            require_admin=False,
            **kwargs,
        )
        _LOGGER.info("JARVIS panel registered: /%s", url_path)
        return module_url
    except ValueError:
        _LOGGER.debug("JARVIS panel /%s already registered (idempotent)", url_path)
        return module_url
    except Exception as exc:
        _LOGGER.error("JARVIS panel registration failed (/%s): %s", url_path, exc)
        return None


async def async_register_panel(hass: HomeAssistant) -> bool:
    """
    Register the JARVIS sidebar panel and hidden /jarvis-kiosk route.

    Returns True on success, False on error.
    Uses panel_custom.async_register_panel which handles idempotency
    internally (raises ValueError on duplicate, which we catch).
    """
    panel_dir = os.path.join(os.path.dirname(__file__), "frontend")
    if not os.path.isdir(panel_dir):
        _LOGGER.error("JARVIS panel: frontend dir not found at %s", panel_dir)
        return False

    js_path = os.path.join(panel_dir, PANEL_JS_FILENAME)
    if not os.path.isfile(js_path):
        _LOGGER.error("JARVIS panel: JS file not found at %s", js_path)
        return False

    # Register static path for serving the frontend dir (both panels' JS live here)
    try:
        await hass.http.async_register_static_paths([
            StaticPathConfig(PANEL_STATIC_URL, panel_dir, cache_headers=False)
        ])
    except Exception as exc:
        _LOGGER.debug("JARVIS panel: static path note: %s", exc)

    # Clean up the old separate Command Center panel from <=6.14.x — it's now
    # folded into the main JARVIS panel, so the standalone entry must go (only
    # if it's actually still registered, else it's just log noise — issue #78).
    _remove_panel_if_present(hass, CMD_URL_PATH)

    # Single combined panel: the JARVIS Command Center (dashboard + cameras +
    # 3D residence + settings + logs all in one).
    main_url = await _register_one(
        hass, panel_dir,
        webcomponent=PANEL_WEBCOMPONENT, url_path=PANEL_URL_PATH,
        title=PANEL_TITLE, icon=PANEL_ICON, js_filename=PANEL_JS_FILENAME,
    )
    if main_url is None:
        return False

    # Kiosk: hidden full-screen wall-tablet view. It lazy-loads the main panel
    # module (passed via config) for the shared 3D residence engine. A kiosk
    # failure is logged inside _register_one but never fails the main panel.
    await _register_one(
        hass, panel_dir,
        webcomponent=KIOSK_WEBCOMPONENT, url_path=KIOSK_URL_PATH,
        title=None, icon=None, js_filename=KIOSK_JS_FILENAME,
        config={"panel_module_url": main_url},
    )
    return True


def async_unregister_panel(hass: HomeAssistant) -> None:
    """Unregister the panels on entry unload. Best-effort, errors non-fatal."""
    panels = hass.data.get(getattr(frontend, "DATA_PANELS", "frontend_panels")) or {}
    for url_path in (PANEL_URL_PATH, KIOSK_URL_PATH):
        if url_path not in panels:
            continue
        try:
            frontend.async_remove_panel(hass, url_path)
            _LOGGER.info("JARVIS panel /%s unregistered", url_path)
        except Exception as exc:
            _LOGGER.debug("JARVIS panel /%s unregister note: %s", url_path, exc)
