"""M18 gap 10 — photo input (vision_chat.py).

Share a picture in the panel chat and ask about it, routed to the Vision role.
The image is request-scoped and never stored. The vision client is injected, so
no real provider/model is needed.
"""
import base64

import pytest

from fakes import FakeHass


@pytest.fixture
def vc(load):
    return load("vision_chat")


def _hass(**cfg):
    h = FakeHass()
    h.data["jarvis"] = {"e": {"runtime_config": dict(cfg)}}
    return h


# A 1x1 PNG, base64 — a valid tiny image for the happy path.
_PNG_1x1 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9"
    "awAAAABJRU5ErkJggg==")
_PNG_URL = f"data:image/png;base64,{_PNG_1x1}"


def _seam(text="A small test image.", record=None):
    def chat(messages=None, max_tokens=None, model_override=None, **kw):
        if record is not None:
            record.append({"messages": messages, "max_tokens": max_tokens,
                           "model_override": model_override})
        return {"text": text}
    return chat


# ── config ────────────────────────────────────────────────────────────────────

def test_enabled_by_default(vc):
    assert vc.photo_chat_enabled(_hass()) is True


def test_disable_via_config(vc):
    assert vc.photo_chat_enabled(_hass(photo_chat_enabled=False)) is False


# ── parse_image ─────────────────────────────────────────────────────────────

def test_parse_valid_png(vc):
    mime, b64 = vc.parse_image(_PNG_URL)
    assert mime == "image/png" and b64 == _PNG_1x1


@pytest.mark.parametrize("bad", ["", "   ", "not-a-data-url", "https://x/y.png"])
def test_parse_rejects_non_data_url(vc, bad):
    with pytest.raises(ValueError):
        vc.parse_image(bad)


def test_parse_rejects_unsupported_mime(vc):
    with pytest.raises(ValueError):
        vc.parse_image("data:image/tiff;base64,AAAA")


def test_parse_rejects_non_base64_header(vc):
    with pytest.raises(ValueError):
        vc.parse_image("data:image/png,rawtext")


def test_parse_rejects_invalid_base64(vc):
    with pytest.raises(ValueError):
        vc.parse_image("data:image/png;base64,@@@notbase64@@@")


def test_parse_rejects_oversize(vc):
    big = base64.b64encode(b"\x00" * (vc.MAX_IMAGE_BYTES + 1024)).decode()
    with pytest.raises(ValueError):
        vc.parse_image(f"data:image/jpeg;base64,{big}")


# ── ask ─────────────────────────────────────────────────────────────────────

async def test_ask_disabled(vc):
    res = await vc.ask(_hass(photo_chat_enabled=False), text="what is this?",
                       image=_PNG_URL, chat=_seam())
    assert res["ok"] is False and res.get("disabled") is True


async def test_ask_rejects_bad_image(vc):
    res = await vc.ask(_hass(), text="hi", image="not-a-data-url", chat=_seam())
    assert res["ok"] is False and "data url" in res["error"].lower()


async def test_ask_happy_path(vc):
    rec = []
    res = await vc.ask(_hass(), text="what is this?", image=_PNG_URL,
                       chat=_seam("It's a 1x1 test pixel.", record=rec))
    assert res["ok"] is True
    assert res["response"] == "It's a 1x1 test pixel."
    # The image was passed through as an image_url content part.
    content = rec[0]["messages"][1]["content"]
    assert any(p.get("type") == "image_url" for p in content)
    assert any(p.get("type") == "text" and "what is this?" in p["text"] for p in content)


async def test_ask_defaults_question(vc):
    rec = []
    await vc.ask(_hass(), text="", image=_PNG_URL, chat=_seam(record=rec))
    content = rec[0]["messages"][1]["content"]
    assert any(p.get("type") == "text" and "image" in p["text"].lower() for p in content)


async def test_ask_prepends_honorific(vc):
    rec = []
    await vc.ask(_hass(), text="what is this?", image=_PNG_URL, honorific="sir",
                 chat=_seam(record=rec))
    content = rec[0]["messages"][1]["content"]
    assert any(p.get("type") == "text" and p["text"].startswith("sir,") for p in content)


async def test_ask_empty_answer_is_error(vc):
    res = await vc.ask(_hass(), text="?", image=_PNG_URL, chat=_seam(text="   "))
    assert res["ok"] is False and "nothing" in res["error"].lower()


async def test_ask_strips_think(vc):
    res = await vc.ask(_hass(), text="?", image=_PNG_URL,
                       chat=_seam(text="<think>pondering</think>A cat."))
    assert res["ok"] is True and res["response"] == "A cat."


async def test_ask_never_raises(vc):
    def boom(**kw):
        raise RuntimeError("provider exploded")
    res = await vc.ask(_hass(), text="?", image=_PNG_URL, chat=boom)
    assert res["ok"] is False and "error" in res


async def test_ask_uses_configured_vision_model(vc):
    rec = []
    await vc.ask(_hass(vision_model="moondream"), text="?", image=_PNG_URL,
                 chat=_seam(record=rec))
    assert rec[0]["model_override"] == "moondream"


# ── privacy: nothing is retained between calls ─────────────────────────────────

async def test_image_not_retained(vc):
    """The module keeps no image state — a second call can't see the first's
    image (structural: there is no store and no retrieval API)."""
    rec_a, rec_b = [], []
    await vc.ask(_hass(), text="a", image=_PNG_URL, chat=_seam(record=rec_a))
    # A different image on the next call; the module holds nothing from the first.
    other = "data:image/png;base64," + base64.b64encode(b"\x89PNG other").decode()
    await vc.ask(_hass(), text="b", image=other, chat=_seam(record=rec_b))
    img_a = next(p for p in rec_a[0]["messages"][1]["content"] if p["type"] == "image_url")
    img_b = next(p for p in rec_b[0]["messages"][1]["content"] if p["type"] == "image_url")
    assert img_a != img_b
    # No module-level attribute holds image bytes after the calls.
    assert not any(_PNG_1x1 in str(getattr(vc, n, "")) for n in dir(vc)
                   if not n.startswith("__"))
