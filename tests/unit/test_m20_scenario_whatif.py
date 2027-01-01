"""M20 acceptance scenario — household what-if, reconstructable from the records
the feature leaves (roadmap M23 DoD, the "What-if" class).

The episode: the owner asks what dropping the heat overnight would do. JARVIS
reads the recorder history, answers with an energy *range* carrying its data
window and M11 claim typing, and — the property that matters — only *offers*:
it applies nothing, and no service call leaves the house. A separate, confirmed
action would be required to actually change the thermostat.

This drives the real whatif.estimate() entry point (resolving the thermostat and
outdoor source, reading history through the injected recorder seam) and
reconstructs the whole episode from its records, the way an M12 scenario is
journal-reconstructable. The formal certification suite stays the 14 M12 systems
classes; this proves the M20 ability's closed loop end to end.
"""
import time

import pytest


class _State:
    def __init__(self, eid, state="", **attrs):
        self.entity_id = eid
        self.state = state
        self.attributes = dict(attrs)


class _States:
    def __init__(self, states):
        self._states = states
        self._by_id = {s.entity_id: s for s in states}

    def async_all(self, domain=None):
        if domain is None:
            return list(self._states)
        return [s for s in self._states if s.entity_id.split(".")[0] == domain]

    def get(self, eid):
        return self._by_id.get(eid)


class _Hass:
    """Minimal hass with a state machine, runtime config, and a service-call sink
    so the scenario can prove nothing was actuated."""

    def __init__(self, states, config):
        self.states = _States(states)
        self.data = {"jarvis": {"e": {"runtime_config": dict(config)}}}
        self.service_calls = []

    class _Services:
        def __init__(self, sink):
            self._sink = sink

        async def async_call(self, domain, service, data=None, **kwargs):
            self._sink.append((domain, service, data))

    @property
    def services(self):
        return _Hass._Services(self.service_calls)


def _series(n, hours_span, value):
    """n evenly spaced (ts, value) outdoor samples spanning `hours_span` hours."""
    start = time.time() - hours_span * 3600.0
    if n == 1:
        return [(start, value)]
    step = (hours_span * 3600.0) / (n - 1)
    return [(start + i * step, value) for i in range(n)]


@pytest.fixture
def whatif(load):
    return load("whatif")


def _house():
    return _Hass(
        states=[
            _State("climate.house", "heat", temperature=21.0,
                   current_temperature=20.0, temperature_unit="°C",
                   friendly_name="House"),
            _State("sensor.outdoor_temp", "5.0", device_class="temperature",
                   friendly_name="Outdoor Temperature"),
        ],
        config={"whatif_outdoor_entity": ["sensor.outdoor_temp"]},
    )


async def test_whatif_answers_with_range_and_window_and_never_applies(whatif):
    hass = _house()
    journal = []   # the episode, reconstructed step by step

    # ── 1. The owner asks a what-if; JARVIS reads 48h of cold outdoor history ──
    async def fake_read(h, eid, hours, *, attr=None):
        assert eid == "sensor.outdoor_temp"
        return _series(50, 49.0, 5.0)

    res = await whatif.estimate(
        hass, change="drop the heat 3 degrees tonight", read=fake_read)
    journal.append(("asked", "drop the heat 3 degrees tonight"))

    # resolved the real thermostat + outdoor source
    assert res["thermostat"] == "climate.house"
    assert res["outdoor_entity"] == "sensor.outdoor_temp"

    # ── 2. The answer is a RANGE, not a point estimate ────────────────────────
    e = res["energy"]
    assert 0 <= e["low_pct"] <= e["high_pct"] <= 100
    assert e["low_pct"] < e["high_pct"]            # reheat discount widens it
    assert e["more_or_less"] == "less"
    journal.append(("range_pct", e["low_pct"], e["high_pct"]))

    # ── 3. The data window travels with the answer ────────────────────────────
    dw = res["data_window"]
    assert dw["samples"] == 50 and dw["hours"] >= 48
    journal.append(("data_window", dw["samples"], dw["hours"]))

    # ── 4. M11 claim typing: observation + inference + prediction all present ──
    types = {c["claim_type"] for c in res["claims"]}
    assert {"observation", "inference", "prediction"} <= types
    journal.append(("claim_types", sorted(types)))

    # ── 5. It only OFFERS — nothing is applied, nothing actuates ──────────────
    assert res["offer"]["apply"] is False
    assert hass.service_calls == []                # no silent apply
    journal.append(("offered_not_applied", res["offer"]["apply"]))

    # ── 6. Reconstruct the whole episode from the records ─────────────────────
    assert [e[0] for e in journal] == [
        "asked", "range_pct", "data_window", "claim_types", "offered_not_applied",
    ]
    # the acceptance condition, restated from the reconstruction:
    assert journal[1][1] < journal[1][2]           # a genuine range
    assert journal[2][1] >= 1 and journal[2][2] >= 48  # a real data window
    assert journal[4][1] is False                  # no silent apply


async def test_whatif_thin_history_says_not_enough_data(whatif):
    # The other half of the acceptance condition: too little history must be
    # reported honestly, never answered as if it were certain.
    hass = _house()

    async def thin_read(h, eid, hours, *, attr=None):
        return _series(3, 2.0, 5.0)   # 2 hours, far below the 48h minimum

    res = await whatif.estimate(
        hass, change="drop the heat 3 degrees tonight", read=thin_read)
    assert res.get("enough_data") is False
    assert hass.service_calls == []
