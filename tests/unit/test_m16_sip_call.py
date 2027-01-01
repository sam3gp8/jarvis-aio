"""M16 — SIP calling slice (sip_call). JARVIS rings a saved contact or a
confirmed number through the owner's configured call service. Off by default;
never dials without a grant or confirmation; the SIP password is write-only
(secrets.yaml), never read back. Sibling of the texting slice (test_sms_link)."""
import pytest

from fakes import FakeHass

OWNER = "+15551230000"
MUM = "+15559870000"
STRANGER = "+15551112222"


@pytest.fixture
def sip(load):
    mod = load("sip_call")
    mod.reset_for_tests()
    yield mod
    mod.reset_for_tests()


def _hass(sip, monkeypatch, cfg=None, services=(("voip", "call"),)):
    cfg = dict(cfg or {})
    monkeypatch.setattr(sip, "_opt", lambda h, k, d=None: cfg.get(k, d))
    h = FakeHass()
    for dom, svc in services:
        h.services.register(dom, svc)
    return h


def _calls(h):
    return list(h.service_calls)


# ── config / gating ───────────────────────────────────────────────────────────
def test_disabled_by_default(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_call_service": "voip.call"})
    assert sip.sip_enabled(h) is False
    assert sip.feature_enabled(h) is False


def test_feature_needs_a_call_service(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_enabled": True})
    assert sip.feature_enabled(h) is False
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call"})
    assert sip.feature_enabled(h) is True


def test_normalize_number(sip):
    assert sip.normalize_number("(555) 123-0000") == OWNER
    assert sip.normalize_number("15551230000") == OWNER
    assert sip.normalize_number("sip:alice@pbx.local") == "sip:alice@pbx.local"
    assert sip.normalize_number("101") == "101"          # a PBX extension
    assert sip.normalize_number("call mum") is None


def test_contacts_only_from_config(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_contacts": {"Mum": "555-987-0000", "x": "junk"}})
    # Only the parseable, owner-entered contact; "junk" is dropped.
    assert sip.contacts(h) == {"mum": MUM}


# ── placing a call ─────────────────────────────────────────────────────────────
async def test_off_by_default_places_no_call(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_call_service": "voip.call",
                                 "sip_contacts": {"Mum": MUM}})
    res = await sip.place_call(h, to="Mum")
    assert "error" in res and _calls(h) == []


async def test_no_call_service_configured_errors(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_contacts": {"Mum": MUM}})
    res = await sip.place_call(h, to="Mum")
    assert "error" in res and _calls(h) == []


async def test_calls_a_saved_contact(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call",
                                 "sip_from": "+15550000000", "sip_contacts": {"Mum": MUM}})
    res = await sip.place_call(h, to="Mum", message="dinner's ready")
    assert res.get("success") is True
    assert len(_calls(h)) == 1
    dom, svc, data = _calls(h)[0]
    assert (dom, svc) == ("voip", "call")
    assert data["number"] == MUM
    assert data["message"] == "dinner's ready"
    assert data["caller_id"] == "+15550000000"


async def test_payload_field_names_are_configurable(sip, monkeypatch):
    # Conform to the call service's convention (gateway or any SIP server) rather
    # than fixing one wire shape: field names + extra fixed fields are configurable.
    h = _hass(sip, monkeypatch, {
        "sip_enabled": True, "sip_call_service": "script.place_call",
        "sip_from": "101", "sip_contacts": {"Mum": MUM},
        "sip_call_number_field": "to", "sip_call_message_field": "say",
        "sip_call_caller_id_field": "from", "sip_call_extra": {"trunk": "gv"},
    }, services=(("script", "place_call"),))
    res = await sip.place_call(h, to="Mum", message="hi")
    assert res.get("success") is True
    data = _calls(h)[0][2]
    assert data == {"trunk": "gv", "to": MUM, "say": "hi", "from": "101"}


def test_default_payload_shape(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_from": "+15550000000"})
    assert sip.build_payload(h, MUM, "hi") == {
        "number": MUM, "message": "hi", "caller_id": "+15550000000"}


def test_default_payload_without_caller_id_matches_google_voice(sip, monkeypatch):
    # google_voice.place_call takes number + message and REJECTS caller_id. With
    # no sip_from set, the default payload is exactly {number, message}.
    h = _hass(sip, monkeypatch, {})
    assert sip.build_payload(h, MUM, "dinner's ready") == {
        "number": MUM, "message": "dinner's ready"}


def test_caller_id_omitted_for_google_voice_even_with_sip_from(sip, monkeypatch):
    # The Google Voice gateway sets the caller ID itself and REJECTS a caller_id
    # field, so JARVIS omits it on that route even when sip_from is set — the fix
    # for Sam's "not a valid option at 'caller_id'" / call never placed.
    h = _hass(sip, monkeypatch, {"sip_call_service": "google_voice.place_call",
                                 "sip_from": "+15550000000"})
    assert sip.build_payload(h, MUM, "hi") == {"number": MUM, "message": "hi"}


def test_caller_id_kept_for_services_that_accept_it(sip, monkeypatch):
    # A non-Google-Voice service still gets the caller_id from sip_from.
    h = _hass(sip, monkeypatch, {"sip_call_service": "voip.call",
                                 "sip_from": "+15550000000"})
    assert sip.build_payload(h, MUM, "hi")["caller_id"] == "+15550000000"


@pytest.mark.parametrize("bad", ["911", "988", "411", "+1 900 555 1212", "19005551212"])
async def test_emergency_and_special_numbers_refused(sip, monkeypatch, bad):
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call"})
    res = await sip.place_call(h, to=bad, confirm=True)
    assert "error" in res and "emergency" in res["error"].lower()
    assert _calls(h) == []


async def test_dispatch_is_non_blocking(sip, monkeypatch):
    # The call must not hold up a voice reply, so it is dispatched blocking=False.
    seen = {}

    async def _spy(domain, service, data=None, blocking=False, **kw):
        seen["blocking"] = blocking
        h.service_calls.append((domain, service, dict(data or {})))

    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call",
                                 "sip_contacts": {"Mum": MUM}})
    monkeypatch.setattr(h.services, "async_call", _spy)
    res = await sip.place_call(h, to="Mum")
    assert res.get("success") is True and res.get("status") == "calling"
    assert seen["blocking"] is False


async def test_calls_owner_own_number(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call",
                                 "sip_from": OWNER})
    res = await sip.place_call(h, to=OWNER)
    assert res.get("success") is True and len(_calls(h)) == 1


@pytest.mark.parametrize("word", ["me", "Me", "myself", "my phone", "the owner"])
def test_owner_words_resolve_to_the_owner_number(sip, monkeypatch, word):
    # "call me" rings the owner's own phone — a standing grant, no confirm.
    h = _hass(sip, monkeypatch, {"sip_from": OWNER})
    dest, granted = sip.resolve_destination(h, word)
    assert dest == OWNER and granted is True


def test_owner_word_without_a_configured_number(sip, monkeypatch):
    # No owner number configured → "me" doesn't resolve (and isn't a bare word).
    h = _hass(sip, monkeypatch, {})
    assert sip.resolve_destination(h, "me") == (None, False)


async def test_call_me_rings_the_owner(sip, monkeypatch):
    # Regression for "Call me and give me an update" being sent as a text/notify:
    # place_call(to="me") rings the owner's phone.
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call",
                                 "sip_from": OWNER})
    res = await sip.place_call(h, to="me", message="an update")
    assert res.get("success") is True
    assert _calls(h)[0][2]["number"] == OWNER


async def test_unsaved_number_without_confirm_refused(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call",
                                 "sip_contacts": {"Mum": MUM}})
    res = await sip.place_call(h, to=STRANGER)
    assert res.get("needs_confirmation") is True
    assert _calls(h) == []                       # nothing dialled (rule 4)


async def test_unsaved_number_with_confirm_places_call(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call"})
    res = await sip.place_call(h, to=STRANGER, confirm=True)
    assert res.get("success") is True
    assert _calls(h)[0][2]["number"] == STRANGER


async def test_transport_missing_errors(sip, monkeypatch):
    # enabled + a contact + a grant, but the configured service isn't installed.
    h = _hass(sip, monkeypatch,
              {"sip_enabled": True, "sip_call_service": "voip.call",
               "sip_contacts": {"Mum": MUM}}, services=())
    res = await sip.place_call(h, to="Mum")
    assert "error" in res and "available" in res["error"] and _calls(h) == []


async def test_unknown_contact_errors(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call"})
    res = await sip.place_call(h, to="Nobody")
    assert "error" in res and _calls(h) == []


async def test_rate_limited(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call"})
    # distinct confirmed numbers so dedup doesn't mask the rate limit
    for i in range(sip.CALL_MAX_PER_WINDOW):
        r = await sip.place_call(h, to=f"+1555000{1000 + i}", confirm=True)
        assert r.get("success") is True
    r = await sip.place_call(h, to="+15550002000", confirm=True)
    assert "error" in r
    assert len(_calls(h)) == sip.CALL_MAX_PER_WINDOW


async def test_dedup_same_number(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {"sip_enabled": True, "sip_call_service": "voip.call",
                                 "sip_contacts": {"Mum": MUM}})
    assert (await sip.place_call(h, to="Mum")).get("success") is True
    assert "error" in await sip.place_call(h, to="Mum")      # within dedup window
    assert len(_calls(h)) == 1


# ── calling-readiness probe (places no call) ──────────────────────────────────
async def test_probe_unavailable_when_service_missing(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {}, services=())
    res = await sip.probe_calling(h)
    assert res["available"] is False and _calls(h) == []


async def test_probe_runs_when_service_present(sip, monkeypatch):
    h = _hass(sip, monkeypatch, {}, services=(("google_voice", "probe_calling"),))
    res = await sip.probe_calling(h)
    assert res["available"] is True
    # the probe is a google_voice call, placed via the comms path, not a dial
    assert _calls(h) == [("google_voice", "probe_calling", {})]


# ── write-only credential ──────────────────────────────────────────────────────
def test_password_is_write_only_everywhere(sip):
    import json as _json
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "jarvis"
    # Not a panel-writable key, and not surfaced in the panel readback.
    ws = (root / "websocket.py").read_text()
    # The password is never a panel-readback field ("sip_password":) nor a
    # panel-writable key ("sip_password",). The only mention is the secrets.yaml
    # key name passed to ha_secrets (secret_key_for("sip_password")).
    assert '"sip_password":' not in ws
    assert '"sip_password",' not in ws
    assert "sip_password_set" in ws            # only the presence flag is surfaced
    # Diagnostics redacts any key whose name contains "password".
    from jc.diagnostics import _redact
    out = _redact({"sip_password": "hunter2", "sip_username": "jarvis"})
    assert out["sip_password"] == "**REDACTED**"
    assert out["sip_username"] == "jarvis"


def test_has_sip_password_reads_presence_only(sip, monkeypatch):
    from jc import ha_secrets
    monkeypatch.setattr(ha_secrets, "get_secret_sync",
                        lambda key, default="", path=None:
                        "hunter2" if key == "jarvis_sip_password" else default)
    assert sip.has_sip_password_sync() is True
    monkeypatch.setattr(ha_secrets, "get_secret_sync",
                        lambda key, default="", path=None: default)
    assert sip.has_sip_password_sync() is False
