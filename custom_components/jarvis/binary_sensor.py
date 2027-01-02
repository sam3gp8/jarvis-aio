"""binary_sensor platform — expose JARVIS's formal Lockdown state to Home
Assistant so automations can react to it (discussion #932).

Registers one entity, ``binary_sensor.jarvis_lockdown``:

  * ``on`` while a formal lockdown is active, ``off`` otherwise;
  * attributes ``reason`` / ``auto`` / ``arm_mode`` / ``since`` /
    ``exempt_windows`` for richer automations (auto = alarm-engaged vs. manual).

The state mirrors :func:`cognitive_core.lockdown_status` and refreshes whenever
the ``jarvis_lockdown_changed`` event fires on the HA bus — the same event an
automation can trigger on directly (``event_type: jarvis_lockdown_changed``).
The value is read once on add, so a lockdown restored across a restart shows
correctly without waiting for an event.

This is the thin Home-Assistant-facing shell; the on/off + attribute mapping
lives in the pure, unit-tested :func:`cognitive_core.lockdown_sensor_view`.
"""
from __future__ import annotations

import logging

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

LOCKDOWN_CHANGED_EVENT = "jarvis_lockdown_changed"


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Register the lockdown binary sensor. Always registered so it is live even
    before the first lockdown; it simply reads ``off`` until one engages."""
    async_add_entities([JarvisLockdownBinarySensor(hass, config_entry)])


class JarvisLockdownBinarySensor(BinarySensorEntity):
    """``binary_sensor.jarvis_lockdown`` — on while a formal lockdown is active."""

    _attr_has_entity_name = True
    _attr_name = "Lockdown"
    _attr_icon = "mdi:shield-lock"
    _attr_should_poll = False

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_lockdown"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="JARVIS",
            manufacturer="Stark Industries",
            model="JARVIS AI Assistant",
        )
        self._apply()

    def _apply(self) -> None:
        """Refresh on/off + attributes from the live lockdown status."""
        try:
            from . import cognitive_core
            view = cognitive_core.lockdown_sensor_view()
        except Exception as exc:  # noqa: BLE001 — never block the entity on a read
            _LOGGER.debug("lockdown sensor read failed: %s", exc)
            view = {"is_on": False, "attributes": {}}
        self._attr_is_on = bool(view.get("is_on"))
        self._attr_extra_state_attributes = dict(view.get("attributes") or {})

    async def async_added_to_hass(self) -> None:
        # Read the current state (covers a lockdown restored across a restart),
        # then follow the transition event the LockdownManager fires.
        self._apply()
        self.async_on_remove(
            self.hass.bus.async_listen(LOCKDOWN_CHANGED_EVENT, self._handle_event))

    @callback
    def _handle_event(self, event: Event) -> None:
        self._apply()
        self.async_write_ha_state()
