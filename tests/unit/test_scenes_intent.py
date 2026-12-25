"""scenes.async_activate_by_intent recovery path must not crash on a punctuation-
only model reply. The LLM is told to return a bare scene id, but a stray reply
like "..." strips to empty; the recovery `.split()[0]` would IndexError (and it
sits outside the try/except, so it would propagate out of the handler).
"""
import pytest

from fakes import FakeHass


@pytest.fixture
def scenes(load):
    return load("scenes")


class _Groq:
    def __init__(self, text):
        self._text = text

    def chat(self, messages=None, **kw):
        return {"text": self._text}


class _Call:
    def __init__(self, intent):
        self.data = {"intent": intent, "announce": False}


async def test_punctuation_only_pick_is_no_match_not_indexerror(scenes):
    h = FakeHass()
    h.states.set("scene.relax", "scening", friendly_name="Relax")
    res = await scenes.async_activate_by_intent(
        h, _Call("something relaxing"), _Groq("...."), "sir", None, [])
    assert res["success"] is False and res["error"] == "no_match"
