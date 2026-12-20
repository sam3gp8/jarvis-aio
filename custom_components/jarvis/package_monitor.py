"""
JARVIS package & mail detection.

Watches porch / doorbell cameras for delivered packages and mail using a focused
vision classification, and tracks per-camera state so:

  • a package is announced ONCE when it arrives — not on every check while it sits
  • mail arrival is announced once
  • a package vanishing while nobody is home is flagged (possible porch theft)

Two things drive it: a low-frequency periodic check (so deliveries that don't
ring the bell are still caught) and the doorbell-press analysis (which already
describes the doorway — we reuse its text, no extra vision call). Both funnel
through the same state machine in `evaluate`.

Vision and capture plumbing is reused from camera.py via lazy import to avoid a
circular dependency; the module itself is otherwise dependency-light.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Per-camera state: entity_id -> {"package": bool, "mail": bool, "count": int,
#                                 "since": datetime, "desc": str}
_STATE: dict[str, dict] = {}

# Serializes evaluate(): it reads the prior state, awaits the announcement, then
# writes the new state. Several paths can now reach it at once (doorbell press +
# doorbell motion fire together; the instant trigger, its follow-up and the
# 15-min sweep can overlap), and without this two evaluations could both see
# "no package yet" and announce the same delivery twice.
_EVAL_LOCK = asyncio.Lock()

# Per-camera, per-kind announcement cooldown. The vision flag can flicker — a
# weak local model, a car passing through frame, one frame that misreads a
# neighbour's mailbox — and a real package or mail persists once it is there. The
# per-camera state machine only suppresses a repeat while the flag stays True; a
# flip back to False and up to True again (or a delivery seen by a second camera)
# would otherwise re-announce the same event. This gate collapses those repeats
# without blocking a genuinely separate delivery hours later.
_ANNOUNCE_CD: dict[str, float] = {}
_ANNOUNCE_COOLDOWN = 1800.0   # 30 minutes


def _announce_gate(entity_id: str, kind: str) -> bool:
    """True — and records the time — if ``kind`` (package/mail/removed) may be
    announced for this camera now; False if it was announced within the cooldown.
    Call it only once an announcement is otherwise going ahead, so a suppressed
    (quiet-hours / switched-off) cycle doesn't burn the window."""
    key = f"{entity_id}:{kind}"
    now = datetime.now(timezone.utc).timestamp()
    if now - _ANNOUNCE_CD.get(key, 0.0) < _ANNOUNCE_COOLDOWN:
        return False
    _ANNOUNCE_CD[key] = now
    return True


# A hard, delivery-wide dedupe: the SAME spoken line cannot repeat within this
# window, whatever camera, kind, or path produced it. The per-camera per-kind
# cooldown above still applies; this is the backstop that guarantees a user never
# hears the same announcement on a loop when an upstream signal flaps (the
# "it's stating it every two minutes" reports). Keyed on the exact message text,
# which also collapses per-location duplicates — every porch camera renders the
# same "…to the front door" line.
_MSG_DEDUPE_WINDOW = 1800.0   # 30 minutes
_SPOKEN_MSG_CD: dict[str, float] = {}


def _speak_gate(msg: str) -> bool:
    """True — and records the time — if this exact announcement may be spoken now;
    False if the identical line was spoken within _MSG_DEDUPE_WINDOW. Call it LAST,
    only once an announcement is otherwise cleared to go, so a suppressed cycle
    doesn't burn the window."""
    now = datetime.now(timezone.utc).timestamp()
    if now - _SPOKEN_MSG_CD.get(msg, 0.0) < _MSG_DEDUPE_WINDOW:
        return False
    _SPOKEN_MSG_CD[msg] = now
    return True


# Stability debounce (hysteresis). The field fault is a doorbell camera whose
# package vision FLAPS present↔absent from one check to the next; before this,
# each flip was a transition that announced (the 2.5s beat can't span a
# cross-cycle flap, and "removed" had no second look at all), so JARVIS recited
# phantom deliveries every couple of minutes. A transition is now committed —
# announced AND mirrored to the kernel — only after the new reading HOLDS for
# this many consecutive evaluations. A flap never accumulates the streak; a real
# delivery does (seen on the instant motion check and its +60s follow-up, or
# across periodic sweeps).
_STABLE_CYCLES = 2


# ── Frame-quality gate (inconclusive handling) ───────────────────────────────
# A frame too dark or too flat to resolve cannot tell a package from an empty
# porch, yet a weak local vision model will still emit package=true on it — the
# classic false "delivery" at dusk or in fog / rain / IR wash-out. We never
# trust a NEW positive from such a frame, and we never flip a present package to
# "removed" from one (that would read as a theft the instant the porch goes
# dark). Instead the detection is treated as INCONCLUSIVE: stay silent, hold the
# last confident verdict. Deterministic and local — no extra model trust, no new
# dependency (Pillow is already used for the blank-frame check).
_MIN_RESOLVE_LUMA = 16.0     # mean brightness below this → too dark to resolve
_MIN_RESOLVE_STDDEV = 10.0   # detail below this → near-flat (fog / haze / filler)


def _frame_resolvable(img: bytes) -> bool:
    """Is this frame bright and detailed enough to trust a delivery verdict?
    True when it can't be measured (no Pillow) — we never block on that basis."""
    try:
        from . import camera as cam
        s = cam.frame_stats(img)
    except Exception:
        return True
    if s is None:
        return True
    mean, std = s[0], s[1]
    return mean >= _MIN_RESOLVE_LUMA and std >= _MIN_RESOLVE_STDDEV


_PKG_KEYWORDS = re.compile(
    r"\b(package|parcel|box|delivery|delivered|amazon|ups|fedex|usps|dhl|"
    r"carton|crate|cardboard)\b", re.I,
)
# Exclude bare "post" — porch posts, lamp posts, and fence posts are architectural
# fixtures, not postal mail.
_MAIL_KEYWORDS = re.compile(
    r"\b(mail|letter|letters|envelope|envelopes|mailman|mail\s*carrier|"
    r"postal|postman|post\s*office)\b", re.I,
)
# Permanent architectural/utility fixtures whose name contains "box" must not
# read as a delivered parcel when scanning free-text descriptions.
_NON_DELIVERY_BOX = re.compile(
    r"\b(?:planter|flower|electrical|utility|junction|fuse|breaker|meter|"
    r"lock|key|storage|trash|mail|letter|post|cable|control|switch|outlet)\s+box(?:es)?\b",
    re.I,
)
# A delivery/postal WORKER or their VEHICLE actively delivering — the evidence
# that a delivery is happening (vs. a package that merely happens to be there).
_CARRIER_KEYWORDS = re.compile(
    r"\b(mailman|mail\s*carrier|postman|postal\s*worker|letter\s*carrier|"
    r"courier|delivery\s*(?:driver|person|man|woman|worker|guy)|"
    r"ups|fedex|usps|dhl|amazon|"
    r"(?:mail|delivery|postal)\s*(?:truck|van|vehicle|car))\b", re.I,
)
# Negated mentions — "no package visible", "not carrying a delivery",
# "without any boxes", "no sign of packages or mail", or key-value negative
# flags (`"package": false`, `mail=false`) — must not count as sightings.
_DELIVERY_WORD = (
    r"(?:package|packages|parcel|parcels|box|boxes|delivery|deliveries|"
    r"mail|letter|letters|envelope|envelopes)\w*"
)
_NEGATION = re.compile(
    r"\b(?:no|not|without|isn'?t|aren'?t|doesn'?t|don'?t|can'?t|cannot|"
    r"unable\s+to|nor|neither|zero|none\s+of|nothing|absent|empty|never|"
    r"lack(?:s|ing)?|no\s+sign\s+of|no\s+signs\s+of|nobody|no\s+one)\b"
    r"(?:\s+(?!but\b)\w+){0,6}?\s+"
    + _DELIVERY_WORD
    + r"(?:\s*(?:,|\bor\b|\band\b|\bnor\b)\s*" + _DELIVERY_WORD + r")*",
    re.I,
)
_KV_FALSE = re.compile(
    r'["\']?\b(?:package|parcel|box|delivery|mail|carrier)\b["\']?\s*[:=]\s*'
    r'["\']?(?:false|no|0|none|null)\b["\']?',
    re.I,
)
_THINK_CLOSED_RE = re.compile(r"<\|?think\|?>.*?<\|?/?think\|?>", re.S | re.I)
_THINK_TAIL_CLOSE_RE = re.compile(r"^.*?</think>|^.*?<\|/think\|>", re.S | re.I)
_THINK_OPEN_RE = re.compile(r"<\|?think\|?>.*$", re.S | re.I)
_DETECTION_KEYS = ("package", "mail", "carrier")

_PKG_PROMPT = (
    "You are inspecting a still frame from a doorway / front-porch / mailbox "
    "security camera. Report the delivery evidence visible RIGHT NOW.\n"
    "• package = a parcel, shipping box, or delivery bag sitting on the ground, "
    "step, porch, or by the door.\n"
    "• mail = letters or envelopes left at the door or in an open mailbox.\n"
    "• carrier = a delivery or postal WORKER, or their VEHICLE, actively "
    "delivering right now: a uniformed mail/parcel carrier, or a mail truck, "
    "postal van, or a USPS / UPS / FedEx / Amazon / DHL delivery vehicle at the "
    "curb, driveway, or mailbox; or a person carrying or setting down a parcel.\n"
    "Ignore permanent fixtures (doormats, planters, porch furniture, posts, "
    "railings, closed mailboxes, decorations, shadows, IR glare), the street, "
    "ordinary passing traffic, and people who are NOT delivering. "
    "If the image is too dark, foggy, glared, or blurry to be sure, or if you "
    "are unsure, answer false for every field — never guess.\n"
    "Respond with ONLY a compact JSON object using JSON booleans (true/false, "
    "never quoted strings) and no other text:\n"
    '{"package": false, "mail": false, "carrier": false, '
    '"count": 0, "description": "<=12 words"}'
)


# ── Detection ────────────────────────────────────────────────────────────────

def _strip_think_tags(text: str) -> str:
    """Remove <think>…</think> (and dangling unclosed <think>…) reasoning
    traces so JSON parsing / text analysis only sees the final answer."""
    if not text:
        return ""
    t = _THINK_CLOSED_RE.sub("", text)
    if "</think>" in t.lower() or "<|/think|>" in t.lower():
        t = _THINK_TAIL_CLOSE_RE.sub("", t)
    t = _THINK_OPEN_RE.sub("", t)
    return t.strip()


def _as_bool(v) -> bool:
    """Coerce JSON boolean-like values safely: "false"/"no"/"0" → False
    (Python's bare bool("false") is True, which turns string-typed negative
    replies into phantom deliveries)."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        return v.strip().lower() in ("true", "yes", "1")
    return False


def _extract_json_dict(text: str) -> Optional[dict]:
    """Extract the detection JSON object from a model reply. Strips <think>
    traces and code fences first, then uses JSONDecoder.raw_decode across `{`
    offsets so stray braces in surrounding text cannot poison parsing."""
    s = _strip_think_tags(text)
    if not s:
        return None
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s).strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict) and any(k in obj for k in _DETECTION_KEYS):
            return obj
    except Exception:
        pass
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        idx = s.find("{", pos)
        if idx < 0:
            return None
        try:
            obj, end = decoder.raw_decode(s, idx)
            if isinstance(obj, dict) and any(k in obj for k in _DETECTION_KEYS):
                return obj
            pos = end
        except Exception:
            pos = idx + 1


def _parse_detection(text: str) -> Optional[dict]:
    """Parse the model's JSON reply; tolerant of code fences / stray prose /
    <think> tags, strict about booleans and schema keys."""
    if not text:
        return None
    d = _extract_json_dict(text)
    if d is None:
        return None
    pkg = _as_bool(d.get("package"))
    try:
        count = int(d.get("count") or (1 if pkg else 0))
    except Exception:
        count = 1 if pkg else 0
    return {
        "package": pkg,
        "mail": _as_bool(d.get("mail")),
        "carrier": _as_bool(d.get("carrier")),
        "count": max(count, 1) if pkg else 0,
        "description": str(d.get("description") or "")[:120],
    }


def detection_from_text(text: str) -> dict:
    """Keyword-based detection from an existing free-text analysis (e.g. the
    doorbell-press description). A cheap reuse — no extra vision call.
    Negated mentions ("no package visible", "package: false") and permanent
    fixtures ("planter box") are stripped first, so text that rules a delivery
    OUT can never announce one (v6.46.0)."""
    cleaned = _strip_think_tags(text or "")
    cleaned = _KV_FALSE.sub(" ", cleaned)
    cleaned = _NEGATION.sub(" ", cleaned)
    cleaned = _NON_DELIVERY_BOX.sub(" ", cleaned)
    has_pkg = bool(_PKG_KEYWORDS.search(cleaned))
    return {
        "package": has_pkg,
        "mail": bool(_MAIL_KEYWORDS.search(cleaned)),
        "carrier": bool(_CARRIER_KEYWORDS.search(cleaned)),
        "count": 1 if has_pkg else 0,
        "description": "",
        "resolvable": None,   # text-derived; no frame was measured for quality
    }


async def detect_on_camera(hass, groq_client, entity_id: str) -> Optional[dict]:
    """Focused package/mail vision classification on a fresh live frame."""
    from . import camera as cam  # lazy to avoid circular import

    try:
        img = await cam._get_best_image(hass, entity_id, prefer_live=True)
    except TypeError:
        # Backward compatibility with minimal 2-arg test stubs for _get_best_image.
        img = await cam._get_best_image(hass, entity_id)
    if not img:
        return None
    # v6.46.0: backend-sourced images (Nest event media, Frigate snapshots)
    # bypass the blank check the standard-snapshot path applies. A black
    # wake-up frame or corrupt event thumbnail fed to the vision model is a
    # classic hallucinated-package source — classify nothing instead.
    try:
        if cam._looks_blank(img):
            _LOGGER.debug("JARVIS package: blank frame from %s — skipping", entity_id)
            return None
    except Exception:
        pass
    # Frame-quality verdict on the real frame (before downscale) — carried on the
    # detection so a NEW positive from a too-dark / hazy frame is held as
    # inconclusive rather than announced (see _confirm_transitions / evaluate).
    resolvable = _frame_resolvable(img)
    img = cam._downscale_jpeg(img)
    provider = cam._cfg_opt(hass, "vision_provider", "groq") or "groq"
    model = cam._cfg_opt(hass, "vision_model", cam.VISION_MODEL) or cam.VISION_MODEL
    thinking = bool(cam._cfg_opt(hass, "vision_thinking_enabled", False))
    client = await cam.async_make_client(hass, provider, model, groq_client)
    if client is None:
        return None
    b64 = base64.b64encode(img).decode()
    no_think = ""
    if not thinking:
        no_think = " Do not output any reasoning, analysis, or <think> tags."
        if "qwen" in (model or "").lower():
            no_think += " /no_think"
    messages = [
        {"role": "system", "content": _PKG_PROMPT},
        {"role": "user", "content": [
            {"type": "image_url",
             "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            {"type": "text",
             "text": "Classify per the instructions. JSON only." + no_think},
        ]},
    ]
    _max_toks_fn = getattr(cam, "_vision_max_tokens", None)
    max_toks = _max_toks_fn(hass, 256, thinking) if callable(_max_toks_fn) else 256

    async def _call_vision(toks: int, think_flag: bool) -> str:
        capped = getattr(cam, "_capped_camera_chat", None)
        kwargs = {
            "messages": messages,
            "max_tokens": toks,
            "temperature": 0.0,
            "model_override": model or None,
            "thinking": think_flag,
        }
        try:
            if callable(capped):
                res = await capped(hass, client, **kwargs)
            else:
                res = await hass.async_add_executor_job(lambda: client.chat(**kwargs))
        except TypeError:
            # Minimal test stubs may not accept thinking/temperature kwargs.
            minimal = {
                "messages": messages,
                "max_tokens": toks,
                "model_override": model or None,
            }
            res = await hass.async_add_executor_job(lambda: client.chat(**minimal))
        return (res.get("text") or "").strip() if isinstance(res, dict) else ""

    try:
        text = await _call_vision(max_toks, thinking)
    except Exception as exc:
        _LOGGER.debug("JARVIS package vision error on %s: %s", entity_id, exc)
        return None

    det = _parse_detection(text)
    if det is None and not thinking and callable(_max_toks_fn):
        # Mirror camera._vision_describe (#520): a reasoning vision model (Qwen)
        # can ignore /no_think on some turns and exhaust the tight budget on
        # <think>, leaving no parseable JSON. Retry once with the larger budget
        # so it has room to finish and emit the JSON object.
        retry_toks = _max_toks_fn(hass, 256, True)
        if retry_toks > max_toks:
            try:
                text = await _call_vision(retry_toks, False)
                det = _parse_detection(text)
            except Exception as exc:
                _LOGGER.debug("JARVIS package vision retry error on %s: %s",
                              entity_id, exc)
                return None

    # Never fall back to keyword-scanning (`detection_from_text`) on a failed
    # JSON-prompt vision reply: truncated JSON (`{"package": false, "mail":
    # false, ...`) or `<think>` text mentioning the prompt's field names matches
    # both keyword regexes and fabricates a (pkg=True, mail=True, n=1) alert on
    # an empty porch. Treat unparseable output as unusable (None).
    if det is None:
        _LOGGER.debug(
            "JARVIS package: unparseable vision reply on %s (%r) — ignoring",
            entity_id, text[:120],
        )
        return None
    det["resolvable"] = resolvable
    return det


# ── Gating helpers ───────────────────────────────────────────────────────────

def _runtime(hass, key, default):
    try:
        from .const import DOMAIN
        for data in (hass.data.get(DOMAIN) or {}).values():
            if isinstance(data, dict) and isinstance(data.get("runtime_config"), dict):
                rc = data["runtime_config"]
                if key in rc:
                    return rc[key]
                break
    except Exception:
        pass
    return default


def _announcements_on(hass) -> bool:
    v = _runtime(hass, "announcements_enabled", True)
    return v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")


def _in_quiet_hours(hass) -> bool:
    try:
        from . import sleep_detection
        return sleep_detection._in_quiet_hours(
            str(_runtime(hass, "observer_quiet_start", "22:00")),
            str(_runtime(hass, "observer_quiet_end", "07:00")),
        )
    except Exception:
        return False


def _anyone_home(hass) -> bool:
    """Best-effort presence. Defaults to True (assume home) when undeterminable —
    so a 'package removed while away' alert never false-fires on unknown state."""
    try:
        persons = hass.states.async_all("person")
        if persons:
            if any(st.state == "home" for st in persons):
                return True
            # All persons known and none home → away
            if all(st.state not in ("unknown", "unavailable") for st in persons):
                return False
        z = hass.states.get("zone.home")
        if z and str(z.state).isdigit():
            return int(z.state) > 0
    except Exception:
        pass
    return True


# Cameras that actually frame a delivery spot — a door, porch, or step — matched
# on whole words and adjacent word pairs (see _name_tokens), never substrings.
_PORCH_TOKENS = {"doorbell", "porch", "stoop", "entryway", "entry", "frontdoor",
                 "vestibule", "portico"}
_PORCH_BIGRAMS = {("front", "door"), ("front", "porch"), ("front", "step"),
                  ("front", "steps"), ("front", "stoop"), ("front", "entry"),
                  ("front", "entrance"), ("side", "door"), ("back", "door"),
                  ("side", "porch"), ("porch", "camera")}
# Wide outdoor panoramas — a package is never "delivered" to the middle of a
# yard, driveway, or street, yet a parked car or a neighbour's mailbox in one of
# these reads as a delivery. They must never drive the porch package sweep, even
# when named "front …" (e.g. ``camera.front_yard``). Kept off the sweep entirely.
_WIDE_VIEW_TOKENS = {"yard", "backyard", "frontyard", "street", "road", "lawn",
                     "garden", "driveway", "curb", "field", "garage", "pool",
                     "patio", "deck", "well", "gate", "parking", "lot"}


def watched_cameras(hass, configured=None) -> list[str]:
    """Resolve which cameras to inspect for packages at a door or porch.

    An explicit configuration wins. Otherwise pick cameras whose name denotes a
    doorway/porch — never a wide yard, driveway, or street panorama, where
    ordinary parked cars and a neighbour's mailbox read as deliveries (a common
    false-announcement source, e.g. a ``camera.front_yard`` matched merely because
    its name contains "front")."""
    if configured:
        if isinstance(configured, str):
            return [configured] if hass.states.get(configured) else []
        return [c for c in configured if hass.states.get(c)]
    out = []
    from .camera import active_camera_states
    for st in active_camera_states(hass):
        toks, pairs = _name_tokens(st)
        if toks & _WIDE_VIEW_TOKENS:
            continue                       # a wide panorama, not a porch view
        if (toks & _PORCH_TOKENS) or (pairs & _PORCH_BIGRAMS) or ("front" in toks):
            out.append(st.entity_id)
    return out


# ── State machine + announcements ────────────────────────────────────────────

def _log(hass, entity_id: str, kind: str, det: dict, source: str) -> None:
    try:
        from .websocket import jarvis_log
        desc = (det.get("description") or "").strip()[:80]
        tail = f" — {desc}" if desc else ""
        jarvis_log("CAMERA", f"{entity_id} package-monitor [{source}]: {kind} "
                             f"(pkg={det.get('package')} mail={det.get('mail')} "
                             f"n={det.get('count')}){tail}")
    except Exception:
        pass
    try:
        from . import observer
        note = {
            "delivered": "A package was delivered",
            "mail": "Mail arrived",
            "removed": "A package was removed",
        }.get(kind, kind)
        observer.record_camera_event(entity_id, note, "delivery",
                                     notable=(kind in ("delivered", "removed", "mail")))
    except Exception:
        pass


async def _mirror_delivery(hass, entity_id: str, action: str,
                           count: int = 0) -> None:
    """MCU Phase D (D3): best-effort, log-only mirror of the package delivery
    lifecycle into the kernel Situation store (via the ``delivery_situation``
    seam). Runs the SQLite write off-loop and swallows any failure — it never
    affects the delivery announcements or state machine."""
    try:
        from . import delivery_situation
        await hass.async_add_executor_job(
            delivery_situation.mirror_delivery_sync, hass, entity_id, action, count)
    except Exception:
        pass


# MCU Phase R (R1b) — delivery enforce kill-switch. When True (default, owner
# approved), the kernel situation store is AUTHORITATIVE for the per-camera
# package-present verdict. Flip to False to revert instantly to the legacy
# in-memory _STATE flag on the next load — a one-line revert. Non-safety: a kernel
# read failure already falls back to legacy, so the worst case under enforce is a
# single mis-timed delivery announcement, never a safety miss.
DELIVERY_SITUATION_ENFORCE = True


async def _kernel_present(hass, entity_id: str):
    """The kernel situation store's per-camera package-present view (True/False),
    or None if it can't be read. Runs the SQLite read off-loop; never raises."""
    try:
        from . import delivery_situation
        return await hass.async_add_executor_job(
            delivery_situation.kernel_package_present_sync, hass, entity_id)
    except Exception:
        return None


async def evaluate(hass, groq_client, honorific, tts_entity, speakers,
                   entity_id: str, det: dict, source: str = "periodic") -> bool:
    """Apply a detection result to per-camera state and announce transitions.
    Serialized so concurrent callers can't double-announce one delivery."""
    async with _EVAL_LOCK:
        return await _evaluate_locked(hass, groq_client, honorific, tts_entity,
                                      speakers, entity_id, det, source)


async def _evaluate_locked(hass, groq_client, honorific, tts_entity, speakers,
                           entity_id: str, det: dict, source: str) -> bool:
    from .tts_helper import async_announce

    prev = _STATE.get(entity_id, {"package": False, "mail": False, "count": 0})
    # Inconclusive frame — too dark / hazy / blurred to resolve a delivery either
    # way. Never guess from it: don't announce, and don't overwrite the tracked
    # present-state, so a porch that merely went dark at dusk is read as neither
    # a delivery nor a theft. A positive confirmed on a good frame is stamped
    # resolvable=True upstream, so this only catches genuinely unresolvable
    # detections; the last confident verdict is held until a clear frame arrives.
    if det.get("resolvable") is False:
        _LOGGER.debug("JARVIS package: inconclusive (unresolvable frame) on %s — "
                      "holding prior state", entity_id)
        return False
    raw_pkg = bool(det.get("package"))
    raw_mail = bool(det.get("mail"))
    legacy_pkg = bool(prev.get("announced_package", prev.get("package", False)))
    announced_mail = bool(prev.get("announced_mail", prev.get("mail", False)))

    # MCU Phase R (R1b) — the kernel situation store, when it has an opinion,
    # remains the AUTHORITATIVE baseline for the per-camera package-present state.
    # It is written only on a COMMITTED transition below, so it tracks the
    # debounced announced state, never the raw flapping reading. Fail-safe: a read
    # error (None) or the kill-switch off falls back to the in-memory flag.
    kernel_present = await _kernel_present(hass, entity_id)
    from . import delivery_situation as _ds
    _ds.record_presence_parity(hass, entity_id, legacy_pkg, kernel_present=kernel_present)
    if DELIVERY_SITUATION_ENFORCE and kernel_present is not None:
        baseline_pkg = kernel_present
        if kernel_present != legacy_pkg:
            # DEBUG, not WARNING: an expected parity/enforce diagnostic (#400 #10).
            _LOGGER.debug("delivery presence ENFORCE: kernel view=%s overrides "
                          "legacy=%s (camera %s)", kernel_present, legacy_pkg, entity_id)
    else:
        baseline_pkg = legacy_pkg

    # ── Stability debounce (hysteresis) ──────────────────────────────────────
    # The present-state only flips after the raw reading has HELD for
    # _STABLE_CYCLES consecutive evaluations, so a camera that flaps present↔absent
    # from one check to the next never produces a transition. This — not the
    # single-cycle verification beat — is what kills the "phantom delivery every
    # two minutes" fault, since the beat's two frames (2.5s apart) both sit inside
    # one flap phase and agree. A real delivery holds across cycles and commits.
    pkg_pending = (int(prev.get("pkg_pending", 0)) + 1) if raw_pkg != baseline_pkg else 0
    mail_pending = (int(prev.get("mail_pending", 0)) + 1) if raw_mail != announced_mail else 0
    committed_pkg, committed_mail = baseline_pkg, announced_mail
    pkg_flip = pkg_pending >= _STABLE_CYCLES
    mail_flip = mail_pending >= _STABLE_CYCLES
    if pkg_flip:
        committed_pkg = raw_pkg
        pkg_pending = 0
    if mail_flip:
        committed_mail = raw_mail
        mail_pending = 0

    quiet = _in_quiet_hours(hass)
    can_speak = _announcements_on(hass) and not quiet
    loc = "the front door"
    spoke = False

    # Package arrival (committed, debounced)
    if pkg_flip and committed_pkg:
        n = det.get("count", 1)
        msg = (f"{honorific}, {n} packages have been delivered to {loc}."
               if n and n > 1 else
               f"{honorific}, a package has been delivered to {loc}.")
        _log(hass, entity_id, "delivered", det, source)
        await _mirror_delivery(hass, entity_id, "delivered", n)
        if can_speak and _announce_gate(entity_id, "package") and _speak_gate(msg):
            await async_announce(hass, msg, tts_entity, speakers, context="package")
            spoke = True
    # Package removed (committed, debounced)
    elif pkg_flip and not committed_pkg:
        away = not _anyone_home(hass)
        _log(hass, entity_id, "removed", det, source)
        await _mirror_delivery(hass, entity_id, "removed", 0)
        if away:
            msg = (f"{honorific}, a package was just removed from {loc} "
                   "while no one is home.")
            if can_speak and _announce_gate(entity_id, "removed") and _speak_gate(msg):
                await async_announce(hass, msg, tts_entity, speakers, context="package")
                spoke = True

    # Mail arrival (committed, debounced)
    if mail_flip and committed_mail:
        msg = f"{honorific}, mail has arrived at {loc}."
        _log(hass, entity_id, "mail", det, source)
        if can_speak and _announce_gate(entity_id, "mail") and _speak_gate(msg):
            await async_announce(hass, msg, tts_entity, speakers, context="package")
            spoke = True

    _STATE[entity_id] = {
        "package": raw_pkg,
        "mail": raw_mail,
        "count": int(det.get("count", 0) or 0),
        "announced_package": committed_pkg,
        "announced_mail": committed_mail,
        "pkg_pending": pkg_pending,
        "mail_pending": mail_pending,
        "since": datetime.now(timezone.utc).replace(tzinfo=None),
        "desc": det.get("description", ""),
    }
    return spoke


def _is_announced(prev: dict, flag: str) -> bool:
    """Whether ``flag`` ('package' or 'mail') is already committed/announced in
    ``prev`` (falling back to the raw key for minimal dicts without
    ``announced_*``). Using the committed state ensures EVERY cycle up to and
    including the committing cycle of _STABLE_CYCLES takes the verification
    beat, rather than skipping it on cycle 2."""
    key = f"announced_{flag}"
    if key in prev:
        return bool(prev[key])
    return bool(prev.get(flag))


def _confirm_transitions(prev: dict, det: dict, det2: Optional[dict]) -> dict:
    """A flag newly flipping True (would announce) must be confirmed by the
    second look AND be resolvable on at least one of the two frames; unconfirmed
    or inconclusive new positives are dropped for this cycle. Established state
    and negative transitions pass through untouched — pickups still register
    from a single frame.

    Two dark or hazy frames both reading "package" are the classic false
    night-time delivery; with no frame bright/detailed enough to resolve it, the
    positive is treated as inconclusive and dropped. A positive that DOES survive
    was confirmed on a good frame, so it is stamped ``resolvable=True`` — that
    stops evaluate()'s inconclusive guard from then suppressing a genuine
    delivery whose first frame happened to be the darker of the two."""
    out = dict(det)
    for flag in ("package", "mail"):
        if det.get(flag) and not _is_announced(prev, flag):
            confirmed = bool(det2 and det2.get(flag))
            measured = [d.get("resolvable") for d in (det, det2)
                        if d is not None and d.get("resolvable") is not None]
            resolvable_ok = (not measured) or any(measured)
            if not (confirmed and resolvable_ok):
                out[flag] = False
                if flag == "package":
                    out["count"] = 0
    if out.get("package") and det2 and det2.get("package"):
        out["count"] = max(int(det.get("count") or 1), int(det2.get("count") or 1))
    if out.get("package") or out.get("mail"):
        out["resolvable"] = True   # survived confirmation on a good frame
    return out


# The verification "beat": when a NEW package/mail positive appears, wait a
# moment and look again before announcing. A single ambiguous frame is never
# ground truth — a car passing through frame, a flickered/compression-artefact
# frame, or a carrier still walking up should not freeze into a false
# "delivered". Two independent frames a beat apart, both agreeing, kill the
# single-frame hallucination class; a real package persists across the beat.
_CONFIRM_BEAT_S = 2.5

# Per-camera in-flight guard and minimum spacing between non-forced sweeps.
# Without this, a single car passing on the street trips several Frigate
# sensors simultaneously (motion + all_occupancy + car_occupancy), launching
# concurrent/back-to-back periodic_check() calls seconds apart that satisfy
# _STABLE_CYCLES=2 in <5s instead of across distinct temporal checks.
_IN_FLIGHT: set[str] = set()
_LAST_SWEEP_TS: dict[str, float] = {}
_MIN_SWEEP_INTERVAL_S = 30.0


async def _confirm_new_positive(hass, groq_client, entity_id: str,
                                prev: dict, det: dict) -> dict:
    """If ``det`` newly flips package/mail True vs ``prev``, take a verification
    beat, look again, and gate the positive on agreement + frame quality
    (``_confirm_transitions``). A negative or already-established detection is
    returned unchanged — no beat, no extra vision call (pickups stay instant)."""
    is_new = (det.get("package") and not _is_announced(prev, "package")) or \
             (det.get("mail") and not _is_announced(prev, "mail"))
    if not is_new:
        return det
    try:
        await asyncio.sleep(_CONFIRM_BEAT_S)
    except Exception:
        pass
    det2 = await detect_on_camera(hass, groq_client, entity_id)
    return _confirm_transitions(prev, det, det2)


async def periodic_check(hass, groq_client, honorific, tts_entity, speakers,
                         configured_camera=None, *, source: str = "periodic",
                         force: bool = False) -> dict:
    """Inspect each watched camera once. Skipped during quiet hours (nothing is
    announced then anyway, and it saves vision calls overnight).

    Concurrent and rapid back-to-back sweeps of the same camera are coalesced
    (unless ``force=True``, used by the manual ``check_packages`` service) so
    a burst of sibling motion sensors cannot collapse ``_STABLE_CYCLES`` into
    a single instant."""
    if _in_quiet_hours(hass):
        return {"skipped": "quiet_hours"}
    cams = watched_cameras(hass, configured_camera)
    checked = 0
    for entity_id in cams:
        if entity_id in _IN_FLIGHT:
            _LOGGER.debug("JARVIS package: sweep already in flight for %s — skipping",
                          entity_id)
            continue
        now = time.monotonic()
        if not force and (now - _LAST_SWEEP_TS.get(entity_id, float("-inf"))) < _MIN_SWEEP_INTERVAL_S:
            _LOGGER.debug("JARVIS package: sweep on %s throttled (<%.0fs since last)",
                          entity_id, _MIN_SWEEP_INTERVAL_S)
            continue
        _IN_FLIGHT.add(entity_id)
        try:
            det = await detect_on_camera(hass, groq_client, entity_id)
            if det is None:
                continue
            # A NEW positive takes a verification beat + a second look before it can
            # announce (v6.46.0: re-capture; v9.253.0: beat + frame-quality gate).
            # Two independent frames a moment apart, both agreeing on a resolvable
            # frame, kill the single-frame hallucination class — at the cost of one
            # extra vision call only when an announcement is on the line.
            prev = _STATE.get(entity_id, {"package": False, "mail": False})
            det = await _confirm_new_positive(hass, groq_client, entity_id, prev, det)
            await evaluate(hass, groq_client, honorific, tts_entity, speakers,
                           entity_id, det, source=source)
            _LAST_SWEEP_TS[entity_id] = time.monotonic()
            checked += 1
        finally:
            _IN_FLIGHT.discard(entity_id)
    return {"checked": checked, "cameras": cams}


async def note_from_doorbell(hass, groq_client, honorific, tts_entity, speakers,
                             entity_id: str, analysis_text: str) -> None:
    """Hook for the doorbell-press flow: derive package/mail from the press
    analysis text (no extra vision call) and run it through the state machine."""
    det = detection_from_text(analysis_text)
    if not (det["package"] or det["mail"]):
        # Nothing delivery-like seen; still record absence so a later pickup of a
        # previously-seen package can be detected — but only if we were tracking
        # this camera already.
        if entity_id not in _STATE:
            return
    else:
        # The press text alone is weak evidence (a keyword in a sentence that
        # may even be describing the absence of a delivery). Before a NEW
        # positive from it can announce, confirm it with an actual vision look
        # after the verification beat — same gate as the periodic sweep.
        prev = _STATE.get(entity_id, {"package": False, "mail": False})
        det = await _confirm_new_positive(hass, groq_client, entity_id, prev, det)
    await evaluate(hass, groq_client, honorific, tts_entity, speakers,
                   entity_id, det, source="doorbell")


# ── Event-driven timeliness (v8.0.0) ─────────────────────────────────────────
# A 15-minute sweep can be minutes late for a silent drop-off. These helpers let
# the integration react the instant porch/doorbell/driveway motion fires (or a
# mailbox opens) so deliveries and mail are announced promptly.

# Matched on whole words (and adjacent word pairs) from the entity id + friendly
# name — never substrings — so an indoor "front room" motion sensor, Tesla
# "sentry mode", or a "voicemail" flag can't trigger porch sweeps / mail alerts.
_DELIVERY_TOKENS = {"doorbell", "porch", "driveway", "entryway", "stoop",
                    "frontdoor", "mailbox", "letterbox", "postbox",
                    "package", "packages", "parcel", "delivery"}
_DELIVERY_BIGRAMS = {("front", "door"), ("front", "porch"), ("front", "yard"),
                     ("front", "gate"), ("front", "step"), ("front", "steps"),
                     ("front", "entry"), ("mail", "box"), ("mail", "slot"),
                     ("package", "box"), ("parcel", "box")}
# Animal-specific object sensors (Frigate dog/cat/bird/deer occupancy) never
# indicate a delivery.
_ANIMAL_TOKENS = {"dog", "cat", "bird", "animal", "deer", "bear", "squirrel",
                  "raccoon", "fox", "horse", "cow", "sheep", "pet"}
# A camera's own package-detection sensor (UniFi Protect, Reolink, …) is often
# exposed with no device_class — accept it when it names a package/delivery.
_PKG_DETECT_TOKENS = {"package", "packages", "parcel", "delivery"}
_MAILBOX_TOKENS = {"mailbox", "letterbox", "postbox", "mail"}
_MAILBOX_BIGRAMS = {("mail", "box"), ("mail", "slot"), ("letter", "box"),
                    ("post", "box")}


def _name_tokens(st) -> tuple[set, set]:
    """Lower-case word tokens and adjacent-word bigrams from an entity's object id
    and friendly name. Pure."""
    text = (st.entity_id.split(".", 1)[-1] + " "
            + str(st.attributes.get("friendly_name", "") or "")).lower()
    words = [w for w in re.split(r"[^a-z0-9]+", text) if w]
    return set(words), set(zip(words, words[1:]))


def delivery_motion_sensors(hass) -> list[str]:
    """binary_sensors whose activation should prompt an immediate delivery check:
    motion/occupancy/opening near the door/porch/driveway/mailbox, or a camera's
    own package-detection sensor. Bounded, best-effort."""
    out: list[str] = []
    try:
        for st in hass.states.async_all("binary_sensor"):
            toks, pairs = _name_tokens(st)
            if toks & _ANIMAL_TOKENS:
                continue
            if not (toks & _DELIVERY_TOKENS or pairs & _DELIVERY_BIGRAMS):
                continue
            dc = st.attributes.get("device_class")
            if dc in ("motion", "occupancy", "presence", "opening", "door") or (
                    dc is None and toks & _PKG_DETECT_TOKENS):
                out.append(st.entity_id)
    except Exception:
        pass
    return out[:20]


def mailbox_sensors(hass) -> list[str]:
    """Contact/opening sensors that specifically represent a mailbox — opening one
    is an unambiguous 'mail is here' signal we can announce without vision.

    A mail-AREA motion / occupancy / presence sensor is NOT such a signal: it
    trips on any movement near the box (wind, an animal, someone walking past)
    and, treated as a mailbox, announced "mail has arrived" on every trip — a
    real source of the repeated false mail alerts. Those device classes are
    excluded here; such a sensor can still prompt a vision check as a delivery-
    motion sensor, where the carrier/mail is actually confirmed on camera."""
    out: list[str] = []
    try:
        for st in hass.states.async_all("binary_sensor"):
            if st.attributes.get("device_class") in ("motion", "occupancy", "presence"):
                continue
            toks, pairs = _name_tokens(st)
            if toks & _MAILBOX_TOKENS or pairs & _MAILBOX_BIGRAMS:
                out.append(st.entity_id)
    except Exception:
        pass
    return out[:10]


_MAIL_VIEW_HINTS = ("mailbox", "letterbox", "postbox", "driveway", "curb", "gate")


def _mail_view_cameras(hass, configured=None) -> list[str]:
    """Cameras that might catch a mail carrier or delivery vehicle: the
    porch/doorbell set (watched_cameras) plus any camera named for the mailbox,
    driveway, curb, or gate. Kept separate from watched_cameras() so the porch
    package sweep isn't widened to street/driveway views."""
    cams = list(watched_cameras(hass, configured))
    if configured:
        return cams
    try:
        from .camera import active_camera_states
        for st in active_camera_states(hass):
            e = st.entity_id
            if e not in cams and any(k in e for k in _MAIL_VIEW_HINTS):
                cams.append(e)
    except Exception:
        pass
    return cams


async def carrier_present(hass, groq_client, configured_camera=None):
    """Confirm an ACTIVE delivery visually before a sensor-triggered mail
    announcement. Looks at the mailbox/porch/driveway cameras for a mail or
    parcel carrier, a delivery vehicle, or mail actually being delivered.

    Returns True when a camera shows a carrier or fresh mail, False when a
    camera was inspected and none did, and None when there is no camera to
    look at — so the caller can fall back to trusting the raw sensor. Never
    raises (returns None on error so the caller falls back)."""
    try:
        if _in_quiet_hours(hass) or not _announcements_on(hass):
            return False   # nothing would be announced now anyway
        cams = _mail_view_cameras(hass, configured_camera)
        if not cams:
            return None    # can't look — let the caller fall back
        looked = False
        for entity_id in cams:
            det = await detect_on_camera(hass, groq_client, entity_id)
            if det is None:
                continue
            looked = True
            # A carrier/mail positive counts only from a frame clear enough to
            # resolve it — a dark/hazy frame is inconclusive, never a confirm.
            if (det.get("carrier") or det.get("mail")) and \
                    det.get("resolvable", True) is not False:
                return True
        return False if looked else None
    except Exception:
        return None


_MAILBOX_CD: dict = {}     # entity_id -> last announce epoch (dedup a bouncy sensor)
_MAILBOX_COOLDOWN = 300.0


async def announce_mail(hass, honorific, tts_entity, speakers,
                        entity_id: str = "") -> bool:
    """Direct 'mail has arrived' announcement for a mailbox opening (no vision).
    Respects quiet hours + the announcements switch, and de-dupes a bouncy sensor
    for a few minutes. Returns whether it spoke. Never raises."""
    try:
        from .tts_helper import async_announce
        if _in_quiet_hours(hass) or not _announcements_on(hass):
            return False
        now = datetime.now(timezone.utc).timestamp()
        if now - _MAILBOX_CD.get(entity_id, 0.0) < _MAILBOX_COOLDOWN:
            return False
        msg = f"{honorific}, mail has arrived."
        if not _speak_gate(msg):   # delivery-wide dedupe (same line can't loop)
            return False
        _MAILBOX_CD[entity_id] = now
        _log(hass, entity_id or "mailbox", "mail",
             {"package": False, "mail": True, "count": 0}, "mailbox")
        await async_announce(hass, msg, tts_entity, speakers, context="package")
        return True
    except Exception:
        return False


def status() -> dict:
    """Current tracked package/mail state, for panel/diagnostics."""
    return {
        eid: {
            "package": s.get("package"),
            "mail": s.get("mail"),
            "count": s.get("count"),
            "desc": s.get("desc", ""),
        }
        for eid, s in _STATE.items()
    }
