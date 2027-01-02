"""Integration test (real Home Assistant, PHACC) for discussion #932:
``binary_sensor.jarvis_lockdown`` registers and tracks the formal lockdown state.

The unit suite proves the event fires and the view mapping; this proves the HA
shell the unit fakes cannot — that the platform forwards, the entity id is the
one the discussion asked for (``binary_sensor.jarvis_lockdown``), and it flips
on/off as the LockdownManager engages/lifts (which fires the bus event the
entity follows).

Only two things are stubbed, mirroring the other integration tests:
  * provider construction (``create_provider``), so setup needs no LLM SDK;
  * ``PLATFORMS`` is narrowed to ``binary_sensor`` for this entry, so setup does
    not pull in HA's heavy conversation backend — exactly the forward the other
    lifecycle tests mock away entirely. binary_sensor is the only platform under
    test here.
"""
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

DOMAIN = "jarvis"
ENTITY_ID = "binary_sensor.jarvis_lockdown"

ENTRY_DATA = {
    "api_key": "", "model": "llama3.1", "honorific": "Sir",
    "llm_provider": "ollama", "llm_base_url": "http://localhost:11434/v1",
    "schema_version": 7,
}


class _FakeProvider:
    name = "fake"

    def chat(self, *a, **k):
        return {"text": "", "tool_calls": [], "raw": None}

    def supports_vision(self):
        return False


async def test_lockdown_binary_sensor_tracks_state(hass):
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, options={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    with patch("custom_components.jarvis.create_provider", return_value=_FakeProvider()), \
         patch("custom_components.jarvis.PLATFORMS", ["binary_sensor"]):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # The platform forwarded and the entity is the id the discussion asked for.
        assert hass.states.get(ENTITY_ID) is not None

        from custom_components.jarvis import cognitive_core

        mgr = cognitive_core._ensure_lockdown_mgr(hass)
        assert mgr is not None

        # Engage → the manager fires jarvis_lockdown_changed → the sensor turns on.
        await mgr.engage("discussion-932", auto=False)
        await hass.async_block_till_done()
        st = hass.states.get(ENTITY_ID)
        assert st.state == "on"
        assert st.attributes.get("reason") == "discussion-932"
        assert st.attributes.get("auto") is False

        # Lift → the sensor turns off again.
        await mgr.disengage("discussion-932 lift", manual=True)
        await hass.async_block_till_done()
        assert hass.states.get(ENTITY_ID).state == "off"

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
