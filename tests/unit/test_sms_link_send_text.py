"""send_text (M16 texting slice): the owner-asked text tool and the Chat-tab
Send box share sms_link.async_send_text. It resolves a recipient (saved SIP
contact, the owner, or a listed number), refuses an un-given number unless the
owner operates it directly (allow_unapproved), needs the transport, and shares
the owner-text rate limit + dedup so neither the model nor the panel can flood a
number."""
import pytest

from fakes import FakeHass

OWNER = "+15551230000"
LISTED = "+15559870000"
STRANGER = "+15550001111"
CONTACT_NUM = "+15553334444"


@pytest.fixture
def sms(load):
    mod = load("sms_link")
    mod.reset_for_tests()
    yield mod
    mod.reset_for_tests()


def _hass(sms, monkeypatch, cfg=None, transport=True, contacts=None):
    cfg = {"sms_owner_number": "(555) 123-0000", **(cfg or {})}
    monkeypatch.setattr(sms, "_opt", lambda h, k, d=None: cfg.get(k, d))
    # resolve_recipient consults saved SIP contacts via `from . import sip_call`.
    sip = load_sip(sms, monkeypatch, contacts or {})
    h = FakeHass()
    h.services.has_service = lambda d, s: transport and (d, s) == ("google_voice", "send_sms")
    return h


def load_sip(sms, monkeypatch, contacts):
    # sms_link does `from . import sip_call`; both resolve to jc.sip_call.
    import importlib
    sip_call = importlib.import_module("jc.sip_call")
    monkeypatch.setattr(sip_call, "contacts", lambda h: dict(contacts))
    return sip_call


def _texts(h):
    return [c for c in h.service_calls if c[0] == "google_voice"]


# ── resolve_recipient ────────────────────────────────────────────────────────

def test_resolve_owner_and_listed_are_approved(sms, monkeypatch):
    h = _hass(sms, monkeypatch, {"sms_allowed_numbers": "555-987-0000"})
    assert sms.resolve_recipient(h, "(555) 123-0000") == (OWNER, True)
    assert sms.resolve_recipient(h, "5559870000") == (LISTED, True)


def test_resolve_unknown_number_is_not_approved(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    assert sms.resolve_recipient(h, "555-000-1111") == (STRANGER, False)


def test_resolve_non_number_non_contact_is_none(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    assert sms.resolve_recipient(h, "somebody") == (None, False)
    assert sms.resolve_recipient(h, "") == (None, False)


def test_resolve_saved_contact_by_name_is_approved(sms, monkeypatch):
    h = _hass(sms, monkeypatch, contacts={"Alex": "555-333-4444"})
    assert sms.resolve_recipient(h, "alex") == (CONTACT_NUM, True)   # case-insensitive


# ── async_send_text guard ────────────────────────────────────────────────────

async def test_sends_to_approved_number(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    out = await sms.async_send_text(h, "(555) 123-0000", "on my way")
    assert out.get("success") is True
    assert _texts(h) == [("google_voice", "send_sms",
                          {"message": "on my way", "recipient": OWNER})]


async def test_refuses_unapproved_number_for_the_model(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    out = await sms.async_send_text(h, "555-000-1111", "hi")
    assert "error" in out and _texts(h) == []


async def test_owner_panel_may_text_an_unlisted_number(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    out = await sms.async_send_text(h, "555-000-1111", "hi",
                                    allow_unapproved=True, kind="panel")
    assert out.get("success") is True
    assert _texts(h)[0][2]["recipient"] == STRANGER


async def test_unknown_recipient_errors(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    out = await sms.async_send_text(h, "nobody", "hi", allow_unapproved=True)
    assert "error" in out and _texts(h) == []


async def test_no_transport_errors(sms, monkeypatch):
    h = _hass(sms, monkeypatch, transport=False)
    out = await sms.async_send_text(h, "(555) 123-0000", "hi")
    assert "error" in out and _texts(h) == []


async def test_empty_message_errors(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    out = await sms.async_send_text(h, "(555) 123-0000", "   ")
    assert "error" in out and _texts(h) == []


async def test_dedup_same_text_same_number(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    assert (await sms.async_send_text(h, "(555) 123-0000", "ping")).get("success") is True
    assert "error" in await sms.async_send_text(h, "(555) 123-0000", "ping")
    assert len(_texts(h)) == 1


async def test_rate_limited(sms, monkeypatch):
    h = _hass(sms, monkeypatch)
    for i in range(sms.OUT_MAX_PER_WINDOW + 3):
        await sms.async_send_text(h, "(555) 123-0000", f"ping {i}")
    assert len(_texts(h)) == sms.OUT_MAX_PER_WINDOW


async def test_failed_send_frees_dedup_for_retry(sms, monkeypatch):
    h = _hass(sms, monkeypatch)

    async def _boom(*a, **k):
        raise RuntimeError("Google said no")
    h.services.async_call = _boom
    out = await sms.async_send_text(h, "(555) 123-0000", "retry me")
    assert "error" in out
    # a later good send of the same text is not blocked by the dedup cache
    h.services.async_call = FakeHass().services.async_call
    assert (await sms.async_send_text(h, "(555) 123-0000", "retry me")).get("success") is True
