"""M16 — visitor dialogue (visitor_dialogue.py).

A bounded listen-reply loop with someone at the door. A visitor is the restricted
audience: JARVIS never discloses occupancy, who's home, names, or schedule — "is
anyone home?" learns nothing. The owner can dictate a line or have JARVIS take a
message. Off by default. The camera speak/listen seams are injected here.
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def vd(load):
    return load("visitor_dialogue")


def _hass(cfg=None):
    h = FakeHass()
    if cfg is not None:
        h.data["jarvis"] = {"e": {"runtime_config": dict(cfg)}}
    return h


def _on():
    return _hass({"visitor_dialogue_enabled": True})


# ── enable switch (off by default) ──────────────────────────────────────────────

def test_disabled_by_default(vd):
    assert vd.visitor_dialogue_enabled(_hass()) is False


def test_can_be_enabled(vd):
    assert vd.visitor_dialogue_enabled(_on()) is True


# ── the privacy denial (acceptance test) ────────────────────────────────────────

@pytest.mark.parametrize("q", [
    "is anyone home?",
    "is anybody home",
    "are you home alone",
    "who's home right now",
    "is Sam home?",
    "when will they be back",
    "what time does he get home",
    "where is everyone",
])
def test_occupancy_and_schedule_are_refused(vd, q):
    reply, _ = vd.restricted_reply(q)
    assert "not able to share" in reply.lower()
    # Never leaks presence either way.
    low = reply.lower()
    for leak in ("yes", "no one", "nobody", "home alone", "they're out", "at work"):
        assert leak not in low


def test_is_occupancy_question(vd):
    assert vd.is_occupancy_question("is anyone home?") is True
    assert vd.is_occupancy_question("I have a package") is False


def test_is_sensitive_includes_schedule(vd):
    assert vd.is_sensitive("when will they be back") is True
    assert vd.is_sensitive("I have a delivery") is False


# ── other visitor intents ───────────────────────────────────────────────────────

def test_delivery_reply(vd):
    reply, action = vd.restricted_reply("I have a package for you")
    assert "leave it" in reply.lower() and action == vd.A_CONTINUE


def test_entry_request_refused(vd):
    reply, action = vd.restricted_reply("can I come in?")
    assert "can't let anyone in" in reply.lower() and action == vd.A_CONTINUE


def test_leaving_ends(vd):
    reply, action = vd.restricted_reply("never mind, I'll come back")
    assert action == vd.A_BYE


def test_take_message_intent(vd):
    _, action = vd.restricted_reply("can you take a message?")
    assert action == vd.A_MESSAGE


def test_unknown_offers_message_failclosed(vd):
    reply, action = vd.restricted_reply("I'm here about the thing from yesterday")
    assert action == vd.A_MESSAGE and "message" in reply.lower()


def test_empty_utterance(vd):
    reply, action = vd.restricted_reply("")
    assert action == vd.A_CONTINUE


# ── take a message → owner ──────────────────────────────────────────────────────

async def test_take_message_notifies_owner(vd):
    sent = []

    async def _notify(hass, msg):
        sent.append(msg)
        return True

    res = await vd.take_message(_on(), "The plumber will come at 3", visitor="Plumber",
                                notify=_notify)
    assert res["success"] and res["delivered"] is True
    assert sent and "Plumber" in sent[0] and "plumber will come" in sent[0].lower()


async def test_take_message_empty(vd):
    res = await vd.take_message(_on(), "   ")
    assert res["success"] is False


# ── the bounded loop (injected speak/listen) ────────────────────────────────────

class _IO:
    """Injectable camera speak/listen: speaks collect, listen replays a script."""
    def __init__(self, script):
        self.said = []
        self._script = list(script)

    async def speak(self, message):
        self.said.append(message)
        return {"success": True}

    async def listen(self):
        if self._script:
            return {"heard": self._script.pop(0)}
        return {"heard": ""}


async def test_dialogue_off_refuses(vd):
    io = _IO([])
    res = await vd.run_dialogue(_hass(), "camera.front_door",
                                speak=io.speak, listen=io.listen)
    assert res["success"] is False and io.said == []


async def test_dialogue_privacy_then_message(vd):
    # Visitor asks occupancy (refused), then leaves a message.
    io = _IO(["is anyone home?", "tell them the roof quote is ready"])

    async def _notify(hass, msg):
        return True

    res = await vd.run_dialogue(_on(), "camera.front_door", max_turns=4,
                                speak=io.speak, listen=io.listen, notify=_notify)
    assert res["success"] is True
    # The occupancy question was refused in JARVIS's spoken lines.
    spoken = " ".join(t.get("jarvis", "") for t in res["transcript"]).lower()
    assert "not able to share" in spoken
    # The follow-up was taken as a message.
    assert res["message"] and "roof quote" in res["message"].lower()


async def test_dialogue_stops_on_silence(vd):
    io = _IO([])   # nothing heard
    res = await vd.run_dialogue(_on(), "camera.front_door",
                                speak=io.speak, listen=io.listen)
    assert res["success"] is True and res["message"] is None
    # Greeted, listened once, heard nothing, stopped.
    assert any("how can i help" in s.lower() for s in io.said)


async def test_dialogue_speak_failure_aborts(vd):
    async def _bad_speak(m):
        return {"success": False, "error": "camera is listen-only"}

    async def _listen():
        return {"heard": "hello"}

    res = await vd.run_dialogue(_on(), "camera.front_door",
                                speak=_bad_speak, listen=_listen)
    assert res["success"] is False and "listen-only" in res["error"]


# ── owner-dictated (verbatim, not restricted) ───────────────────────────────────

async def test_say_to_visitor_verbatim(vd):
    io = _IO([])
    res = await vd.say_to_visitor(_on(), "camera.front_door",
                                  "I'll be right there", speak=io.speak)
    assert res["success"] and io.said == ["I'll be right there"]


async def test_say_to_visitor_off(vd):
    res = await vd.say_to_visitor(_hass(), "camera.front_door", "hi")
    assert res["success"] is False
