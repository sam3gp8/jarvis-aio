"""M18 acceptance scenario — photo input, reconstructable from the records the
feature leaves (roadmap M23 DoD, the "Photo input" class).

The episode: the owner shares a photo with a question. JARVIS answers it through
the Vision role, holding the image only for that one call — it is never stored
and never carried into the next person's turn. A malformed image is refused
cleanly rather than sent on.

This drives the real vision_chat.ask() entry point with an injected chat seam
(so no provider is needed) and reconstructs the episode from its records. The
formal certification suite stays the 14 M12 systems classes; this proves the M18
photo-input ability's closed loop end to end.
"""
import base64

import pytest


class _Hass:
    """Minimal hass: runtime config, an executor that runs inline, and a
    service-call sink so the scenario can prove the image path actuates nothing."""

    def __init__(self, cfg=None):
        self.data = {"jarvis": {"e": {"runtime_config": dict(cfg or {})}}}
        self.service_calls = []

    async def async_add_executor_job(self, func, *args):
        return func(*args)

    class _Services:
        def __init__(self, sink):
            self._sink = sink

        async def async_call(self, domain, service, data=None, **kwargs):
            self._sink.append((domain, service, data))

    @property
    def services(self):
        return _Hass._Services(self.service_calls)


def _png_data_url(payload: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(payload).decode("ascii")


@pytest.fixture
def vc(load):
    return load("vision_chat")


async def test_photo_is_answered_and_held_only_for_the_call(vc):
    hass = _Hass()
    journal = []
    seen_images = []          # every image the Vision role was handed, per call

    def fake_chat(*, messages, max_tokens, model_override=None):
        # capture the image part the model received this call
        for m in messages:
            if m.get("role") == "user":
                for part in m["content"]:
                    if part.get("type") == "image_url":
                        seen_images.append(part["image_url"]["url"])
        return {"text": "A grey tabby cat sitting on a windowsill."}

    # ── 1. Resident A shares a photo and asks about it ────────────────────────
    res = await vc.ask(hass, text="what is this?",
                       image=_png_data_url(b"AAAA-resident-A"), chat=fake_chat)
    assert res["ok"] is True and "cat" in res["response"].lower()
    journal.append(("answered_A", res["response"]))

    # ── 2. Resident B shares a DIFFERENT photo in a later turn ────────────────
    res2 = await vc.ask(hass, text="and this?",
                        image=_png_data_url(b"BBBB-resident-B"), chat=fake_chat)
    assert res2["ok"] is True
    journal.append(("answered_B", res2["response"]))

    # ── 3. Each answer saw ONLY its own image — nothing was retained or carried
    #       across residents, and no module global holds the bytes ─────────────
    assert len(seen_images) == 2 and seen_images[0] != seen_images[1]
    # no image bytes linger at module scope (the image is request-scoped)
    mod_globals = {k: v for k, v in vars(vc).items()
                   if isinstance(v, (bytes, bytearray))}
    assert mod_globals == {}          # no image bytes linger at module scope
    journal.append(("request_scoped", len(seen_images)))

    # ── 4. Nothing actuated — a photo answer touches no device ────────────────
    assert hass.service_calls == []
    journal.append(("no_actuation", True))

    assert [e[0] for e in journal] == [
        "answered_A", "answered_B", "request_scoped", "no_actuation"]


async def test_a_malformed_image_is_refused_cleanly(vc):
    hass = _Hass()
    res = await vc.ask(hass, text="what is this?",
                       image="data:text/plain;base64,aGVsbG8=", chat=lambda **k: {})
    assert res["ok"] is False and res.get("error")
    assert hass.service_calls == []
