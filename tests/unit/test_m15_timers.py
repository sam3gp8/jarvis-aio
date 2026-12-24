"""M15 — countdown timers (timers.py + the offline local_engine intents).

JARVIS sets kitchen-style timers that live in its own persistent SQLite store, so
a named timer survives a restart and fires once; setting, querying and cancelling
all work with the cloud down. These tests drive the store against a temp DB and a
FakeHass, and exercise the offline intents and the firing (fire-once) path.
"""
from datetime import datetime, timedelta

import pytest

from fakes import FakeHass


@pytest.fixture
def timers(load, tmp_path):
    mod = load("timers")
    mod.DB_PATH = tmp_path / "timers.db"   # isolate each test's store
    return mod


@pytest.fixture
def le(load, timers):
    # local_engine imports `from . import timers`; depending on the `timers`
    # fixture guarantees its temp DB_PATH is set first.
    return load("local_engine")


def _hass(cfg=None):
    h = FakeHass()
    if cfg is not None:
        h.data["jarvis"] = {"e": {"runtime_config": dict(cfg)}}
    return h


# ── enable switch ────────────────────────────────────────────────────────────

def test_enabled_by_default(timers):
    assert timers.timers_enabled(_hass()) is True


def test_can_be_turned_off(timers):
    assert timers.timers_enabled(_hass({"timers_enabled": False})) is False


# ── duration parsing ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,secs", [
    ("ten minutes", 600),
    ("10 minutes", 600),
    ("1 hour 30 minutes", 5400),
    ("90 seconds", 90),
    ("an hour", 3600),
    ("half an hour", 1800),
    ("an hour and a half", 5400),
    ("a minute and a half", 90),
    ("quarter of an hour", 900),
    ("5 min", 300),
])
def test_parse_duration(timers, text, secs):
    assert timers.parse_duration(text) == secs


@pytest.mark.parametrize("text", ["set a timer", "the pasta timer", "", "soon"])
def test_parse_duration_none(timers, text):
    assert timers.parse_duration(text) is None


@pytest.mark.parametrize("text,secs,label", [
    ("set a ten minute timer", 600, ""),
    ("set a pasta timer for 15 minutes", 900, "pasta"),
    ("start a timer for 5 minutes", 300, ""),
    ("set a 20 minute laundry timer", 1200, "laundry"),
])
def test_parse_timer_phrase(timers, text, secs, label):
    assert timers.parse_timer_phrase(text) == (secs, label)


def test_human_duration(timers):
    assert timers.human_duration(600) == "10 minutes"
    assert timers.human_duration(5400) == "1 hour 30 minutes"
    assert timers.human_duration(90) == "1 minute 30 seconds"
    assert timers.human_duration(1) == "1 second"


# ── store ops ─────────────────────────────────────────────────────────────────

async def test_start_and_query(timers):
    h = _hass()
    res = await timers.start_timer(h, seconds=600, label="pasta")
    assert res["success"] and res["label"] == "pasta" and res["seconds"] == 600
    q = await timers.query_timers(h)
    assert q["count"] == 1
    t = q["timers"][0]
    assert t["phrase"] == "pasta timer" and 595 <= t["remaining_s"] <= 600


async def test_start_rejects_bad_duration(timers):
    h = _hass()
    assert (await timers.start_timer(h, label="x"))["success"] is False       # no duration
    assert (await timers.start_timer(h, seconds=0))["success"] is False        # too short
    assert (await timers.start_timer(h, seconds=99999))["success"] is False    # > 24h


async def test_start_parses_duration_string(timers):
    h = _hass()
    res = await timers.start_timer(h, duration="ten minutes", label="pasta timer")
    assert res["success"] and res["seconds"] == 600 and res["label"] == "pasta"


async def test_query_by_label(timers):
    h = _hass()
    await timers.start_timer(h, seconds=600, label="pasta")
    await timers.start_timer(h, seconds=300, label="laundry")
    q = await timers.query_timers(h, label="pasta")
    assert q["count"] == 1 and q["timers"][0]["phrase"] == "pasta timer"


async def test_query_none_running(timers):
    q = await timers.query_timers(_hass())
    assert q["count"] == 0 and q["any_running"] is False


# ── cancel ────────────────────────────────────────────────────────────────────

async def test_cancel_the_only_one(timers):
    h = _hass()
    await timers.start_timer(h, seconds=600, label="pasta")
    res = await timers.cancel_timer(h)
    assert res["success"] and res["cancelled"] == 1
    assert (await timers.query_timers(h))["count"] == 0


async def test_cancel_by_name(timers):
    h = _hass()
    await timers.start_timer(h, seconds=600, label="pasta")
    await timers.start_timer(h, seconds=300, label="laundry")
    res = await timers.cancel_timer(h, label="pasta")
    assert res["success"] and res["cancelled"] == 1
    left = await timers.query_timers(h)
    assert left["count"] == 1 and left["timers"][0]["phrase"] == "laundry timer"


async def test_cancel_ambiguous_asks(timers):
    h = _hass()
    await timers.start_timer(h, seconds=600, label="pasta")
    await timers.start_timer(h, seconds=300, label="laundry")
    res = await timers.cancel_timer(h)
    assert res["success"] is False and len(res["options"]) == 2


async def test_cancel_all(timers):
    h = _hass()
    await timers.start_timer(h, seconds=600, label="pasta")
    await timers.start_timer(h, seconds=300, label="laundry")
    res = await timers.cancel_timer(h, label="all")
    assert res["success"] and res.get("all") and res["cancelled"] == 2


async def test_cancel_unknown(timers):
    h = _hass()
    await timers.start_timer(h, seconds=600, label="pasta")
    res = await timers.cancel_timer(h, label="rice")
    assert res["success"] is False and "rice" in res["error"]


async def test_cancel_none_running(timers):
    assert (await timers.cancel_timer(_hass()))["success"] is False


# ── firing: survives restart, fires once ───────────────────────────────────────

async def test_fire_due_once_and_survives_restart(timers):
    h = _hass()
    spoken = []

    async def _announce(hass, text, tts, speakers):
        spoken.append(text)

    # A timer whose fire time is already in the past (as if set before a restart).
    past = datetime.now() - timedelta(seconds=5)
    tid = timers.store_add("pasta", past, 600)
    assert tid > 0

    # A fresh store object would read the same DB (restart) — it's still due.
    assert len(timers.store_due()) == 1

    fired = await timers.fire_due_timers(h, "sir", None, [], announce=_announce)
    assert fired == ["pasta timer"]
    assert spoken == ["sir, your pasta timer is up."]

    # Fires exactly once: a second sweep announces nothing (atomic claim).
    fired2 = await timers.fire_due_timers(h, "sir", None, [], announce=_announce)
    assert fired2 == [] and spoken == ["sir, your pasta timer is up."]


async def test_not_yet_due_does_not_fire(timers):
    h = _hass()
    await timers.start_timer(h, seconds=600, label="pasta")
    fired = await timers.fire_due_timers(h, "sir", None, [], announce=lambda *a: None)
    assert fired == []


async def test_claim_is_atomic(timers):
    timers.store_add("x", datetime.now() - timedelta(seconds=1), 60)
    due = timers.store_due()
    assert timers.store_claim(due[0]["id"]) is True
    assert timers.store_claim(due[0]["id"]) is False   # already claimed


# ── offline intents (local_engine) — work with the cloud down ───────────────────

async def test_offline_set(timers, le):
    h = _hass()
    r = await le._try_timer_command(h, "set a ten minute timer")
    assert r is not None and r.success and "10 minutes" in r.text
    assert (await timers.query_timers(h))["count"] == 1


async def test_offline_set_named(timers, le):
    h = _hass()
    r = await le._try_timer_command(h, "set a pasta timer for 15 minutes")
    assert r is not None and r.success and "pasta timer" in r.text.lower()
    q = await timers.query_timers(h)
    assert q["timers"][0]["phrase"] == "pasta timer"


async def test_offline_query(timers, le):
    h = _hass()
    await timers.start_timer(h, seconds=600, label="pasta")
    r = await le._try_timer_command(h, "how long is left on the pasta timer")
    assert r is not None and r.success and "left on the pasta timer" in r.text


async def test_offline_cancel(timers, le):
    h = _hass()
    await timers.start_timer(h, seconds=600, label="pasta")
    r = await le._try_timer_command(h, "cancel the pasta timer")
    assert r is not None and r.success
    assert (await timers.query_timers(h))["count"] == 0


async def test_offline_set_without_duration_defers(timers, le):
    # "set a timer" with no duration → the agent asks online, not a bad guess.
    assert await le._try_timer_command(_hass(), "set a timer") is None


async def test_offline_ignores_non_timer(timers, le):
    h = _hass()
    assert await le._try_timer_command(h, "read my email") is None
    assert await le._try_timer_command(h, "turn on the kitchen light") is None


# ── agent dispatch (manage) ────────────────────────────────────────────────────

async def test_manage_dispatch(timers):
    h = _hass()
    assert (await timers.manage(h, action="set", duration="ten minutes",
                                label="pasta"))["success"]
    assert (await timers.manage(h, action="query"))["count"] == 1
    assert (await timers.manage(h, action="cancel", label="pasta"))["success"]
    assert (await timers.manage(h, action="bogus"))["success"] is False

# ── Home Assistant callback thread-safety ─────────────────────────────────────

async def test_timer_watcher_tick_is_marked_as_ha_callback(timers):
    h = _hass()
    captured = {}

    def tracker(cb):
        captured["callback"] = cb
        return lambda: None

    watcher = timers.TimerWatcher(
        h, lambda: "sir", lambda: None, lambda: [], tracker=tracker
    )
    await watcher.async_start()

    tick = captured["callback"]
    assert getattr(tick, "_hass_callback", False) is True

    tick(None)
    assert len(h._tasks) == 1
    h.close_pending()

