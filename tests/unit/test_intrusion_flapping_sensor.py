"""Regression tests for the flaky-door-sensor false-alarm class (v9.369.0).

The live report: a garage door CONTACT kept dropping to "Unknown" and bouncing
back (the HA timeline showed Closed → Unknown → Closed, never Open), and JARVIS
cried wolf about a "possible intrusion" all day — re-alerting roughly every five
minutes, wording a door contact as "motion", and not stood down by call-offs.

These pin the fixes:
  * a perimeter opening that reads unavailable/unknown is NOT an opening — a
    sensor that only ever flaps closed→unknown→closed (never "open") can never
    seed an intrusion;
  * but a sensor that actually reads OPEN alerts right away, dropout or not — a
    real door opening is never delayed or swallowed (no settle/hold window);
  * one opening alerts ONCE (not every cooldown) — it re-arms only when it
    AFFIRMATIVELY closes, then a genuine reopen alerts again;
  * a breach/person-anchored away alert says "a possible entry", never "motion";
  * a true motion anchor still says "motion".

Vision veto is pinned off so these assert purely on the seed/wording logic;
the veto has its own tests.
"""
import pytest

CFG = {"honorific": "sir", "intrusion_vision_veto": False}


@pytest.fixture(autouse=True)
def _reset_calloff():
    """The intrusion module's call-off window is a module global; a test that
    sets it must not leak a future call-off into the next test/file (which would
    silently suppress its intrusions). Reset before and after each test."""
    import sys

    def _reset():
        m = sys.modules.get("jc.intrusion")
        if m is not None:
            m._called_off_until = 0.0
    _reset()
    yield
    _reset()


@pytest.fixture
def safety(cognitive_core, fake_hass):
    return cognitive_core.SafetyManager(fake_hass, dict(CFG))


def _away(hass):
    hass.states.set("person.sam", "not_home")
    hass.states.set("device_tracker.sam_phone", "not_home")


async def _check(safety, hass, sleeping=False, anyone_home=False):
    action = await safety._check_intrusion(anyone_home=anyone_home, sleeping=sleeping)
    hass.close_pending()
    return action


def _is_intrusion(a):
    return a is not None and str(a.get("type", "")).startswith("intrusion")


# ── a sensor dropping to unavailable/unknown is not an opening ────────────────

async def test_unavailable_or_unknown_is_not_an_opening(safety, fake_hass):
    # A sensor reading unavailable/unknown is non-committal — not "open". With no
    # confident open and no person, there is nothing to seed an intrusion.
    _away(fake_hass)
    for state in ("unavailable", "unknown"):
        safety._last_intrusion_alert = 0.0
        safety._investigation = None
        fake_hass.states.set("binary_sensor.garage_door_2_contact", state,
                             device_class="door")
        assert not _is_intrusion(await _check(safety, fake_hass))


async def test_open_right_after_a_dropout_still_alerts(safety, fake_hass):
    # SAFETY (the point the hold would have broken): a sensor that drops out and
    # comes back reading a CONFIDENT open must alert immediately — someone could
    # have opened the door while it was briefly offline. No settle/hold delay.
    _away(fake_hass)
    eid = "binary_sensor.garage_door_2_contact"
    fake_hass.states.set(eid, "unavailable", device_class="door")
    assert not _is_intrusion(await _check(safety, fake_hass))

    safety._last_intrusion_alert = 0.0
    safety._investigation = None
    fake_hass.states.set(eid, "on", device_class="door")   # back, and OPEN
    assert _is_intrusion(await _check(safety, fake_hass))


async def test_unknown_then_open_then_closed_quickly_still_alerts(safety, fake_hass):
    # The coordinator's case: a door that reads unknown, then open, then closed in
    # quick succession (someone opens the door and steps in while the sensor is
    # flaky) must STILL alert on the open — the open is a real entry, not held.
    _away(fake_hass)
    eid = "binary_sensor.garage_door_2_contact"
    fake_hass.states.set(eid, "unknown", device_class="door")
    assert not _is_intrusion(await _check(safety, fake_hass))

    safety._last_intrusion_alert = 0.0
    safety._investigation = None
    fake_hass.states.set(eid, "on", device_class="door")
    assert _is_intrusion(await _check(safety, fake_hass))

    # It closes seconds later; the alert already fired (it is not retroactively
    # swallowed), and the close simply re-arms the de-dup for the next opening.
    safety._last_intrusion_alert = 0.0
    safety._investigation = None
    fake_hass.states.set(eid, "off", device_class="door")
    assert not _is_intrusion(await _check(safety, fake_hass))


# ── a call-off quiets the nuisance, but a genuinely new opening pierces it ─────

async def test_calloff_suppresses_open_breach_but_new_opening_pierces(
        safety, fake_hass, load):
    import time as _t
    intr = load("intrusion")
    _away(fake_hass)
    # First opening alerts, establishing the alerted-already de-dup.
    fake_hass.states.set("binary_sensor.garage_door_2_contact", "on",
                         device_class="door")
    assert _is_intrusion(await _check(safety, fake_hass))

    # The user calls it off. The SAME still-open door must now stay quiet…
    intr._called_off_until = _t.time() + intr._CALLOFF_COOLDOWN
    safety._investigation = None
    safety._last_intrusion_alert = 0.0
    assert not _is_intrusion(await _check(safety, fake_hass))

    # …but a GENUINELY NEW opening during the call-off window must still alert —
    # a real break-in right after a nuisance dismissal is never swallowed.
    safety._investigation = None
    safety._last_intrusion_alert = 0.0
    fake_hass.states.set("binary_sensor.front_door", "on", device_class="door")
    assert _is_intrusion(await _check(safety, fake_hass))


async def test_contact_that_only_ever_flaps_unknown_never_alerts(safety, fake_hass):
    # Closed → Unknown → Closed, never Open (Sam's HA timeline). A contact that
    # never reports open can never seed an intrusion.
    _away(fake_hass)
    for state in ("off", "unavailable", "off", "unknown", "off"):
        safety._last_intrusion_alert = 0.0
        safety._investigation = None
        fake_hass.states.set("binary_sensor.garage_door_2_contact", state,
                             device_class="door")
        assert not _is_intrusion(await _check(safety, fake_hass))


# ── one sustained opening alerts once, not every cooldown ────────────────────

async def test_sustained_open_alerts_once_then_stays_silent(safety, fake_hass):
    _away(fake_hass)
    fake_hass.states.set("binary_sensor.garage_door_2_contact", "on",
                         device_class="door")
    first = await _check(safety, fake_hass)
    assert _is_intrusion(first) and first["type"] == "intrusion_investigating"

    # Investigation clears and the cooldown lapses, but the SAME opening is still
    # open — it must NOT re-fire a brand-new alert (the "every 5 minutes" storm).
    safety._investigation = None
    safety._last_intrusion_alert = 0.0
    second = await _check(safety, fake_hass)
    assert not _is_intrusion(second)


async def test_affirmative_close_then_reopen_re_alerts(safety, fake_hass):
    _away(fake_hass)
    fake_hass.states.set("binary_sensor.garage_door_2_contact", "on",
                         device_class="door")
    assert _is_intrusion(await _check(safety, fake_hass))

    # It AFFIRMATIVELY closes (re-arms the de-dup)…
    safety._investigation = None
    safety._last_intrusion_alert = 0.0
    fake_hass.states.set("binary_sensor.garage_door_2_contact", "off",
                         device_class="door")
    assert not _is_intrusion(await _check(safety, fake_hass))

    # …then a GENUINE reopen is a new event and alerts again.
    safety._investigation = None
    safety._last_intrusion_alert = 0.0
    fake_hass.states.set("binary_sensor.garage_door_2_contact", "on",
                         device_class="door")
    assert _is_intrusion(await _check(safety, fake_hass))


async def test_a_different_opening_still_alerts(safety, fake_hass):
    _away(fake_hass)
    fake_hass.states.set("binary_sensor.garage_door_2_contact", "on",
                         device_class="door")
    assert _is_intrusion(await _check(safety, fake_hass))

    # A DIFFERENT door opens while the first is still open → a new opening alerts.
    safety._investigation = None
    safety._last_intrusion_alert = 0.0
    fake_hass.states.set("binary_sensor.front_door", "on", device_class="door")
    assert _is_intrusion(await _check(safety, fake_hass))


# ── wording: a door breach is "a possible entry", never "motion" ─────────────

async def test_breach_alert_says_possible_entry_not_motion(safety, fake_hass):
    _away(fake_hass)
    fake_hass.states.set("binary_sensor.garage_door_2_contact", "on",
                         device_class="door")
    action = await _check(safety, fake_hass)
    msg = action["message"].lower()
    assert "possible entry" in msg
    assert "motion at" not in msg


async def test_motion_anchor_still_says_motion(safety, fake_hass):
    # Interior motion present alongside the breach → anchor on motion, and that
    # genuinely IS motion, so the "motion at …" wording is correct.
    _away(fake_hass)
    fake_hass.states.set("binary_sensor.front_door", "on", device_class="door")
    fake_hass.states.set("binary_sensor.hall_motion", "on", device_class="motion")
    action = await _check(safety, fake_hass)
    assert "motion" in action["message"].lower()


async def test_sleep_breach_says_possible_entry(safety, fake_hass):
    # Household asleep (home, not away): a breach is phrased as a possible entry.
    fake_hass.states.set("person.sam", "home")
    fake_hass.states.set("binary_sensor.garage_door_2_contact", "on",
                         device_class="door")
    action = await _check(safety, fake_hass, sleeping=True, anyone_home=True)
    assert _is_intrusion(action)
    assert "possible entry" in action["message"].lower()
