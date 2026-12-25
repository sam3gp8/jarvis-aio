"""
JARVIS identity resolver — "who is JARVIS talking to right now?"

Per-person identity is the keystone the curated knowledge store's `subject` field
was built for. This resolver fuses the signals already available in the home into
a best-guess person + confidence, and is deliberately *tiered* so it works for
everyone, with or without a GPU:

  Tier 1 — presence            (no GPU)   who's home, via HA person.* entities.
                                          A sole occupant is a strong signal.
  Tier 2 — recent face         (optional) Frigate/DoubleTake recognitions from
                                          recognition.py. Runs on Frigate, not the
                                          HA box — no local GPU needed.
  Tier 3 — voice fingerprint   (optional, GPU) a pluggable provider, OFF by
                                          default. When a GPU voice-id backend is
                                          registered it contributes the strongest
                                          vote (voice is the most direct "who's
                                          speaking" signal). Until then: no-op.

The default tiers (presence + face) give a non-power-user a working identity
system with zero setup and no GPU. Power users add accuracy by enabling the
voice-fingerprint tier once their GPU server is online.

Config (all via jarvis_config, sensible defaults):
  identity_enabled            (default True)
  identity_min_confidence     (default 0.45)  below ⇒ "unknown"
  identity_voice_fingerprint  (default False) the GPU tier
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Optional

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

UNKNOWN = "unknown"

# PARITY (#237, Phase I½2): resolve() packages its verdict as a
# kernel.identity_fabric.IdentityAssertion, runs the fabric resolver over it, and
# logs an AGREEMENT/DIVERGENCE flag against the legacy "known person" decision —
# observe-only, drives nothing (enforce on one identity-sensitive path is the next
# rung, owner-gated). The fabric encodes identity ≠ presence: only face /
# voiceprint establish *who*; sole-occupant, room and proximity are presence, so
# they map to METHOD_PRESENCE and can never `establishes_identity` — which is
# exactly where the fabric is EXPECTED to diverge from the legacy resolver (it
# treats a confident presence prior as "known"). Flip IDENTITY_FABRIC_SHADOW to
# False to silence it; resolve() returns exactly the same Identification either way.
IDENTITY_FABRIC_SHADOW = True

# PARITY (#237, Epistemic Fabric — Uncertainty): resolve() packages its fused
# verdict as a kernel.uncertainty.Uncertain (value=person, the computed
# confidence, basis=the methods that voted, resolver=what would settle a weak
# read), logs its epistemic band, AND compares whether gating on the band
# (is_actionable, ≥ the believed threshold) would AGREE with the legacy
# min-confidence "known" decision. They diverge in the
# [identity_min_confidence, actionable) band, where legacy acts on a verdict the
# fabric would still call a guess — the fabric being the more conservative of the
# two. Observe-only: nothing gates on the band yet (enforce, where a decision
# gates on it, is owner-gated). Flip UNCERTAINTY_SHADOW to False to silence it;
# resolve() returns the same Identification either way.
UNCERTAINTY_SHADOW = True

# ENFORCE (#237, Epistemic Fabric — Uncertainty): resolve() gates a confident
# identity on the epistemic BAND, not merely the legacy min-confidence threshold:
# a verdict in the [identity_min_confidence, actionable) region — one legacy calls
# "known" but the fabric still calls a GUESS — is treated as NOT identified, so the
# read falls toward MORE confirmation. Downward-only and safety-forward (it only
# ever WITHHOLDS an identification, never widens one); its own kill-switch,
# independent of the identity-fabric (presence≠identity) gate; fail-safe = the
# legacy decision on any fault. DEFAULT ON (owner-promoted, 9.50.0) because the
# safe direction for a security-adjacent gate is to ask when unsure — but fully
# kill-switchable: set `uncertainty_enforce: false` (or `UNCERTAINTY_ENFORCE` off)
# to revert to the legacy min-confidence decision. A sole-occupant read is exactly
# at the actionable band, so it is never gated; only genuinely ambiguous
# multi-signal reads in the narrow [0.45, 0.60) region ask for more confirmation.
UNCERTAINTY_ENFORCE = True


def _uncertainty_enforce_on() -> bool:
    """True when epistemic-band identity gating is active. DEFAULT ON, kill-switched
    by the module flag (`UNCERTAINTY_ENFORCE`) or the `uncertainty_enforce` config
    key set to False. Never raises."""
    if not UNCERTAINTY_ENFORCE:
        return False
    try:
        if _cfg("uncertainty_enforce", True) is False:
            return False
    except Exception:  # pragma: no cover - defensive
        pass
    return True

# How long a resolved identity assertion stays fresh (seconds) — matches the
# face-recency window so a stale recognition expires rather than lingering.
_IDENTITY_TTL_SECS = 300.0


def _emit_identity_fabric_parity(person: str, confidence: float, methods, now: float,
                                 legacy_known: bool) -> None:
    """Build the IdentityAssertion view of a resolve() verdict, run it through the
    fabric resolver, and log agreement vs the legacy "known person" decision.

    Picks the strongest *identifying* method present (face > voice); a verdict
    resting only on presence-class signals (sole-occupant / room / proximity /
    home-prior) is METHOD_PRESENCE — present, not identified. Observe-only,
    best-effort, never raises."""
    try:
        from .kernel import identity_fabric as IF
        ms = set(methods or ())
        if "face" in ms:
            method, source = IF.METHOD_FACE, IF.SOURCE_CAMERA
        elif "voice" in ms:
            method, source = IF.METHOD_VOICEPRINT, IF.SOURCE_VOICE
        else:
            method, source = IF.METHOD_PRESENCE, IF.SOURCE_CAMERA
        a = IF.assert_identity(
            normalize(person),
            source=source,
            method=method,
            confidence=confidence,
            ttl=_IDENTITY_TTL_SECS,
            evidence=tuple(sorted(ms)),
            now=(lambda: now),
        )
        res = IF.resolve([a], now=now)
        fabric_subject = res.subject if res.established else None
        legacy_subject = normalize(person) if legacy_known else None
        agree = fabric_subject == legacy_subject
        _LOGGER.debug(
            "identity_fabric(parity): %s legacy=%s fabric=%s (method=%s conf=%.2f)",
            "AGREEMENT" if agree else "DIVERGENCE",
            legacy_subject, fabric_subject, a.authentication_method, a.confidence)
        if not agree and legacy_subject and fabric_subject is None \
                and method == IF.METHOD_PRESENCE:
            # The expected, instructive divergence — the identity ≠ presence rule.
            _LOGGER.debug("identity_fabric(parity): legacy treated presence as "
                          "identity for %s; fabric withholds (not identifying)",
                          legacy_subject)
    except Exception:   # pragma: no cover - defensive
        pass


def compare_pipeline_parity(hass, legacy_ident: "Identification", *,
                            device_id=None, area_id=None, user_id=None,
                            now: Optional[float] = None) -> dict:
    """Compare a legacy :class:`Identification` against the standardized M2
    assertion pipeline (:func:`resolve_assertions`) and log parity evidence.
    Observe-only; never raises."""
    try:
        legacy_subject = requester_subject(legacy_ident)
        pipe_res = resolve_assertions(
            hass, device_id=device_id, area_id=area_id, user_id=user_id, now=now
        )
        pipe_subject = pipe_res.effective_subject
        agree = pipe_subject == legacy_subject
        _LOGGER.debug(
            "identity_pipeline(parity): %s legacy=%s pipeline=%s "
            "(contested=%s conf=%.2f assertions=%d)",
            "AGREEMENT" if agree else "DIVERGENCE",
            legacy_subject, pipe_subject, pipe_res.contested,
            pipe_res.confidence, len(pipe_res.supporting),
        )
        return {
            "agree": agree,
            "legacy_subject": legacy_subject,
            "pipeline_subject": pipe_subject,
            "contested": pipe_res.contested,
            "confidence": pipe_res.confidence,
            "assertion_count": len(pipe_res.supporting),
        }
    except Exception:  # pragma: no cover - observe-only, never raises
        return {
            "agree": True,
            "legacy_subject": None,
            "pipeline_subject": None,
            "contested": False,
            "confidence": 0.0,
            "assertion_count": 0,
        }


def _emit_identity_uncertainty_shadow(person: str, confidence: float, methods,
                                      legacy_known: bool) -> None:
    """Package resolve()'s verdict as a kernel.uncertainty.Uncertain, log its
    epistemic band, and compare band-actionability against the legacy "known"
    decision (parity). Observe-only, best-effort, never raises.

    The value is the resolved person (or UNKNOWN when the legacy decision would
    not treat it as known); the confidence is resolve()'s own fused score; the
    basis is the methods that voted; and a weak read names what evidence would
    resolve it — an honest 'known / believed / guessed / unknown' instead of a
    bare name. Parity: whether acting on the band (``is_actionable``) agrees with
    ``legacy_known`` — a DIVERGENCE means the two thresholds disagree for this
    confidence, which is expected in the [min_confidence, actionable) band."""
    try:
        from .kernel import uncertainty as U
        basis = "+".join(sorted(methods or ())) or "no_signal"
        value = normalize(person) if legacy_known else UNKNOWN
        resolver = ("" if confidence >= U.DEFAULT_ACTIONABLE
                    else "a face recognition or voiceprint")
        u = U.assess(value, confidence, basis=basis, resolver=resolver)
        band_actionable = u.is_actionable()
        agree = band_actionable == bool(legacy_known)
        _LOGGER.debug(
            "identity_uncertainty(parity): %s legacy_known=%s band_actionable=%s "
            "[band=%s basis=%s]",
            "AGREEMENT" if agree else "DIVERGENCE",
            bool(legacy_known), band_actionable, u.band, basis)
    except Exception:   # pragma: no cover - defensive
        pass
DEFAULT_PERSONAL_SUBJECT = "primary"  # fallback knowledge subject when unresolved

# Tier weights (the most a tier can contribute toward a single person).
_W_SOLE_OCCUPANT = 0.6
_W_HOME_PRIOR = 0.15
_W_FACE = 0.8
_W_VOICE = 0.9
# Room-scoped attribution (v6.77.0): when a room's own presence/recognition
# says exactly one person is in it, an event in THAT room is very likely theirs
# even with several people home. This is the signal that unlocks per-person
# routines in a multi-occupant house, where sole-occupancy almost never holds.
_W_ROOM_SOLE = 0.75      # only this person detected in the event's room
_W_ROOM_PRESENT = 0.30   # this person is among those detected in the room
_W_PROXIMITY = 0.35      # nearest-person by device/BLE proximity to the area
_ROOM_FRESH_SECS = 300.0 # room recognition older than this stops counting
_FACE_RECENCY_WINDOW = 300.0  # seconds; a face older than this carries no weight


@dataclass
class Identification:
    person: str = UNKNOWN
    confidence: float = 0.0
    method: str = "none"
    candidates: dict = field(default_factory=dict)

    @property
    def known(self) -> bool:
        return self.person != UNKNOWN


# ── voice-fingerprint seam (GPU provider plugs in here) ──────────────────────

_VOICE_PROVIDER: Optional[Callable[[HomeAssistant, Optional[str]], dict]] = None


def register_voice_provider(fn: Optional[Callable[[HomeAssistant, Optional[str]], dict]]) -> None:
    """
    Register a voice-fingerprint backend. `fn(hass, device_id) -> {person: score}`
    with score in 0..1. Pass None to clear. This is the seam a local GPU voice-id
    model plugs into; until one is registered the voice tier contributes nothing.
    """
    global _VOICE_PROVIDER
    _VOICE_PROVIDER = fn


def has_voice_provider() -> bool:
    return _VOICE_PROVIDER is not None


def _voice_votes(hass: HomeAssistant, device_id: Optional[str]) -> dict:
    if _VOICE_PROVIDER is None:
        return {}
    try:
        return _VOICE_PROVIDER(hass, device_id) or {}
    except Exception as exc:
        _LOGGER.debug("identity: voice provider failed: %s", exc)
        return {}


# ── helpers ──────────────────────────────────────────────────────────────────

def normalize(name: str) -> str:
    """A stable subject id from a display name (e.g. 'Sam Smith' -> 'sam_smith')."""
    return "_".join((name or "").strip().lower().split())


def subject_for(ident: Identification) -> str:
    """The knowledge `subject` to attribute to — the person, or the default."""
    return normalize(ident.person) if ident.known else DEFAULT_PERSONAL_SUBJECT


def _cfg(key: str, default):
    try:
        from . import jarvis_config
        return jarvis_config.get(key, default)
    except Exception:
        return default


def _home_people(hass: HomeAssistant) -> list[str]:
    try:
        from . import presence
        summary = presence.get_presence_summary(hass)
        return [p["name"] for p in summary.get("people", [])
                if p.get("state") == "home" and p.get("name")]
    except Exception as exc:
        _LOGGER.debug("identity: presence read failed: %s", exc)
        return []


def _face_votes(hass: HomeAssistant, now: float) -> dict:
    """Recent Frigate/DoubleTake recognitions → {name: weight}."""
    votes: dict = {}
    try:
        from . import recognition
        seen = recognition.who_is_where(hass)  # {camera_entity: name}
        for cam, name in seen.items():
            rec = recognition.last_seen_at(hass, cam) or {}
            conf = float(rec.get("confidence", 0.7))
            age = float(rec.get("age_seconds", 0.0))
            recency = max(0.0, 1.0 - age / _FACE_RECENCY_WINDOW)
            if recency > 0 and name:
                votes[name] = max(votes.get(name, 0.0), _W_FACE * conf * recency)
    except Exception as exc:
        _LOGGER.debug("identity: face read failed: %s", exc)
    return votes


# ── resolve ──────────────────────────────────────────────────────────────────

def _room_votes(hass: HomeAssistant, area_id: Optional[str], now: float) -> dict:
    """Who is detected in THIS room right now → {name: weight} (v6.77.0).

    Uses camera face recognition mapped to areas: if the only person recently
    recognised in the event's room is Eliana, a light change in that room is
    almost certainly hers even if three people are home. This is what makes
    per-person attribution work in a multi-occupant house — sole-occupancy
    across the whole house is rare; sole-occupancy of a ROOM is common."""
    votes: dict = {}
    if not area_id:
        return votes
    try:
        from . import recognition, audio_routing
        seen = recognition.who_is_where(hass) or {}   # {camera_entity: name}
        in_room: dict = {}
        for cam, name in seen.items():
            if not name or name == UNKNOWN:
                continue
            try:
                cam_area = audio_routing.entity_area(hass, cam)
            except Exception:
                cam_area = None
            if cam_area != area_id:
                continue
            rec = recognition.last_seen_at(hass, cam) or {}
            age = float(rec.get("age_seconds", 0.0))
            if age > _ROOM_FRESH_SECS:
                continue
            conf = float(rec.get("confidence", 0.7))
            recency = max(0.0, 1.0 - (age / _ROOM_FRESH_SECS))
            in_room[name] = max(in_room.get(name, 0.0), conf * recency)
        if not in_room:
            return votes
        # exactly one person seen in the room ⇒ strong; several ⇒ weaker each
        weight = _W_ROOM_SOLE if len(in_room) == 1 else _W_ROOM_PRESENT
        for name, strength in in_room.items():
            votes[name] = weight * max(0.25, strength)
    except Exception as exc:
        _LOGGER.debug("identity: room votes failed: %s", exc)
    return votes


def _proximity_votes(hass: HomeAssistant, area_id: Optional[str]) -> dict:
    """Nearest-person by device/BLE proximity to the event's area (v6.77.0).

    Reads device_tracker entities that report an area or a BLE-proxy room
    (e.g. Bermuda/ESPresense style trackers whose state names a room). Only
    contributes when a tracker actually resolves to the same area."""
    votes: dict = {}
    if not area_id:
        return votes
    try:
        from . import audio_routing
        for st in hass.states.async_all("device_tracker"):
            name = (st.attributes.get("friendly_name") or "").strip()
            owner = st.attributes.get("person") or _owner_from_tracker(hass, st.entity_id)
            who = owner or name
            if not who:
                continue
            # a tracker whose STATE is a room name, or whose entity sits in the area
            state_area = str(st.state or "").strip().lower().replace(" ", "_")
            try:
                ent_area = audio_routing.entity_area(hass, st.entity_id)
            except Exception:
                ent_area = None
            if state_area and state_area == str(area_id).lower():
                votes[normalize(who)] = max(votes.get(normalize(who), 0.0), _W_PROXIMITY)
            elif ent_area and ent_area == area_id:
                votes[normalize(who)] = max(votes.get(normalize(who), 0.0),
                                            _W_PROXIMITY * 0.6)
    except Exception as exc:
        _LOGGER.debug("identity: proximity votes failed: %s", exc)
    return votes


def _owner_from_tracker(hass: HomeAssistant, tracker_id: str) -> Optional[str]:
    """Find which person entity claims this device_tracker."""
    try:
        for st in hass.states.async_all("person"):
            devs = st.attributes.get("device_trackers") or []
            if tracker_id in devs:
                return st.attributes.get("friendly_name") or st.entity_id.split(".")[-1]
    except Exception:
        pass
    return None


# Phase I½ — kernel.identity_fabric ENFORCE (owner-gated, #237). When enabled, a
# "known person" verdict that rests ONLY on presence-class signals (sole-occupant
# / home-prior / room / proximity) is downgraded to UNKNOWN: presence locates a
# body, it does not establish WHO — only a face or voiceprint does. Default OFF so
# shipping is behaviour-preserving; the household flips `identity_fabric_enforce`
# after watching the identity_fabric(parity) divergence log. Fail-safe: any error
# leaves the legacy verdict untouched (never downgrades on error).
IDENTITY_FABRIC_ENFORCE = False


def _identity_fabric_enforce_on() -> bool:
    """True when the identity-fabric enforce flip is active (module flag or the
    `identity_fabric_enforce` config key). Never raises."""
    if IDENTITY_FABRIC_ENFORCE:
        return True
    try:
        return bool(_cfg("identity_fabric_enforce", False))
    except Exception:
        return False


def _fabric_establishes_identity(methods) -> bool:
    """Whether a resolve() verdict carries an *identifying* signal — a face or
    voiceprint. A verdict resting only on presence-class methods (sole-occupant /
    home-prior / room / proximity) does NOT establish identity, mirroring
    kernel.identity_fabric's identity ≠ presence rule. Fail-safe: returns True on
    any error so enforce never downgrades a verdict it couldn't classify."""
    try:
        ms = set(methods or ())
        return ("face" in ms) or ("voice" in ms)
    except Exception:
        return True


def _emit_security_shadow(*, closed: bool, note: str) -> None:
    """Phase AE (MCU Certification — shadow): observe a `security` scenario
    (ambiguous identity → deny / confirm) into the ONE shared certification ledger
    via cognitive_core.

    Closure is reserved for a REAL identity decision so the signal is meaningful
    (audit 2026-10 §B2): a confident CONFIRM backed by an identity-establishing
    method (face/voice), or an ENFORCED deny (presence located a body but could not
    establish WHO, so the fabric refused). A plain low-confidence UNKNOWN is a weak,
    inconclusive read — exercised but NOT closed. Observe-only; kill-switched inside
    cognitive_core; never raises into the resolver."""
    try:
        from . import cognitive_core
        from .kernel import certification as CERT
        cognitive_core.certification_observe(
            CERT.SECURITY, closed_loop=bool(closed), note=note)
    except Exception:
        pass


def resolve(hass: HomeAssistant, *, device_id: Optional[str] = None,
            area_id: Optional[str] = None, now: Optional[float] = None) -> Identification:
    """
    Fuse available signals into a best-guess person + confidence. Returns an
    Identification with person == 'unknown' when nothing is confident enough.
    Pure-ish (reads hass state); safe to call on every turn.
    """
    if not bool(_cfg("identity_enabled", True)):
        return Identification(UNKNOWN, 0.0, "disabled")

    now = now if now is not None else time.time()
    votes: dict = defaultdict(float)
    # Every tier aggregates under a NORMALIZED subject key so one person's signals
    # never split across casing/spacing variants — e.g. "Sam" from the face/presence
    # tiers vs "sam" from the room and proximity tiers. That split used to land the
    # same person in two rival vote entries, deflating the fused confidence and the
    # decisiveness margin and defeating multi-occupant room attribution. ``display``
    # maps each normalized key back to the first (best) display name seen — presence
    # and face run first and carry proper casing — so the returned person keeps it.
    display: dict = {}
    methods: set = set()

    def _vote(name: str, w: float) -> None:
        key = normalize(name)
        if not key:
            return
        votes[key] += w
        display.setdefault(key, name)

    # Tier 1 — presence
    home = _home_people(hass)
    if len(home) == 1:
        _vote(home[0], _W_SOLE_OCCUPANT)
        methods.add("sole_occupant")
    elif len(home) > 1:
        for name in home:
            _vote(name, _W_HOME_PRIOR)
        methods.add("home_prior")

    # Tier 2 — recent face (optional)
    for name, w in _face_votes(hass, now).items():
        _vote(name, w)
        methods.add("face")

    # Tier 2b — ROOM-SCOPED signals (v6.77.0). resolve() has always accepted an
    # area_id; now it uses it. Who is in the room where the event happened is
    # the strongest practical signal in a multi-occupant house.
    for name, w in _room_votes(hass, area_id, now).items():
        _vote(name, w)
        methods.add("room")

    # Tier 2c — device/BLE proximity to that room
    for name, w in _proximity_votes(hass, area_id).items():
        _vote(name, w)
        methods.add("proximity")

    # Tier 3 — voice fingerprint (optional, GPU)
    if bool(_cfg("identity_voice_fingerprint", False)):
        for name, score in _voice_votes(hass, device_id).items():
            _vote(name, _W_VOICE * float(score))
            methods.add("voice")

    if not votes:
        return Identification(UNKNOWN, 0.0, "no_signal")

    ranked = sorted(votes.items(), key=lambda kv: kv[1], reverse=True)
    person_key, top = ranked[0]
    person = display.get(person_key, person_key)
    second = ranked[1][1] if len(ranked) > 1 else 0.0

    # Confidence rewards both absolute evidence AND a decisive margin over the
    # runner-up. A lone weak vote, or a near-tie, stays low.
    decisiveness = (top - second) / top if top > 0 else 0.0
    confidence = min(1.0, top) * (0.5 + 0.5 * decisiveness)
    candidates = {display.get(k, k): round(v, 3) for k, v in ranked}

    min_conf = float(_cfg("identity_min_confidence", 0.45))
    legacy_known = confidence >= min_conf

    if IDENTITY_FABRIC_SHADOW:
        _emit_identity_fabric_parity(person, confidence, methods, now, legacy_known)  # #237
    if UNCERTAINTY_SHADOW:
        _emit_identity_uncertainty_shadow(person, confidence, methods, legacy_known)  # #237

    if not legacy_known:
        # Weak, inconclusive read — exercised but not a clean decision, so open.
        _emit_security_shadow(closed=False, note="low-confidence read (inconclusive)")
        return Identification(UNKNOWN, round(confidence, 3), "low_confidence", candidates)

    # Epistemic-band enforce (owner-gated, default OFF): a verdict that clears
    # min_confidence but whose confidence is below the actionable (BELIEVED) band —
    # the [min_confidence, actionable) region the uncertainty parity emit measures —
    # is only a GUESS, so it is treated as not-yet-identified and the read falls
    # toward MORE confirmation, never less. Downward-only and safety-forward (it
    # only withholds an identification, never widens one); fail-safe = the legacy
    # decision; its own kill-switch, independent of the identity-fabric gate below.
    if _uncertainty_enforce_on():
        try:
            from .kernel import uncertainty as U
            if not U.assess(person, confidence).is_actionable():
                _emit_security_shadow(
                    closed=False,
                    note="identity band below actionable (guessed) — not identified")
                return Identification(UNKNOWN, round(confidence, 3),
                                      "band_not_actionable", candidates)
        except Exception:  # pragma: no cover - defensive
            pass

    # Phase I½ enforce (default OFF): presence locates a body but does not
    # establish WHO — only face / voiceprint do. When the flip is on, a confident
    # verdict resting only on presence-class signals is downgraded to UNKNOWN.
    if _identity_fabric_enforce_on() and not _fabric_establishes_identity(methods):
        # Enforced deny — the fabric refused to treat presence as identity: a real
        # security decision, so it CLOSES the loop.
        _emit_security_shadow(closed=True, note="enforced deny: presence is not identity")
        return Identification(UNKNOWN, round(confidence, 3), "presence_not_identity", candidates)

    # A confident identity established. Closure requires an identity-ESTABLISHING
    # method (face/voice); a confident verdict resting only on presence-class votes
    # is a located body, not an established WHO, so it stays open.
    _established = _fabric_establishes_identity(methods)
    _emit_security_shadow(
        closed=_established,
        note=("identity confirmed (face/voice)" if _established
              else "located, not identity-established (presence-class only)"))
    return Identification(person, round(confidence, 3),
                          "+".join(sorted(methods)), candidates)


def resolve_subject(hass: HomeAssistant, **kwargs) -> str:
    """Convenience: resolve and return the knowledge subject id directly."""
    return subject_for(resolve(hass, **kwargs))


def quick_person(hass: HomeAssistant, area_id: Optional[str] = None) -> str:
    """
    Cheap identity for high-volume callers (the state-change listener). As of
    v6.77.0 this is ROOM-AWARE: pass the event's area_id and room-scoped
    presence/recognition is used, so attribution works in a multi-occupant house
    instead of only when exactly one person is home. Falls back to the old
    sole-occupant behaviour when no area is known or nothing resolves.
    """
    return quick_identify(hass, area_id).person


def quick_identify(hass: HomeAssistant, area_id: Optional[str] = None) -> Identification:
    """Room-aware identity WITH confidence and candidates (v6.77.0).

    Returns a full Identification so callers can store partial certainty
    ("probably Sam, 0.62") instead of discarding everything short of certain.
    Deliberately skips the expensive voice tier — this runs on every state
    change — but does use presence, face, room, and proximity signals."""
    if not bool(_cfg("identity_enabled", True)):
        return Identification(UNKNOWN, 0.0, "disabled")
    try:
        room_ident = None
        if area_id:
            # full fusion (minus voice, which resolve() gates behind config)
            room_ident = resolve(hass, area_id=area_id)
            if room_ident.known:
                return room_ident
            # room resolution inconclusive — fall through to whole-home presence
            # so a sole occupant is still attributed (v6.85.0). Returning
            # 'unknown' here starved single-person homes of attribution, so no
            # per-person routines ever formed.
        home = _home_people(hass)
        if len(home) == 1:
            return Identification(home[0], _W_SOLE_OCCUPANT, "sole_occupant",
                                  {home[0]: _W_SOLE_OCCUPANT})
        # multi-occupant: keep the room's probable candidates if resolve found any
        if room_ident is not None and room_ident.candidates:
            return room_ident
        if len(home) > 1:
            cands = {n: _W_HOME_PRIOR for n in home}
            return Identification(UNKNOWN, 0.0, "ambiguous_home", cands)
    except Exception as exc:
        _LOGGER.debug("identity: quick_identify failed: %s", exc)
    return Identification(UNKNOWN, 0.0, "no_signal")


# ── M2: Persisted identity revocation & standardized assertion pipeline ───────

import threading as _threading

_REVOCATION_LOCK = _threading.Lock()
_REVOCATION_CACHE: Optional[dict[str, float]] = None
_REVOCATION_CACHE_PATH: Optional[str] = None
_DEVICE_ASSERTION_MAX_AGE = 300.0
_FACE_ASSERTION_TTL = 300.0
_VOICE_ASSERTION_TTL = 60.0
_SESSION_ASSERTION_TTL = 300.0
_DEVICE_SUFFIXES = ("_phone", "_mobile", "_iphone", "_android")


def requester_subject(ident: Optional[Identification]) -> Optional[str]:
    """Return the normalized subject for a known ``ident``, or ``None`` when
    unknown. Unlike :func:`subject_for`, missing identity NEVER defaults to
    ``"primary"`` / owner (#M2)."""
    if ident is None or not getattr(ident, "known", False):
        return None
    norm = normalize(getattr(ident, "person", "") or "")
    return norm or None


def _revocation_file(hass=None) -> str:
    from . import paths as _paths
    return _paths.config_path_str("jarvis", "identity_revocations.json", hass=hass)


def _reset_revocation_cache_for_tests() -> None:
    """Clear in-memory revocation cache so tests can simulate a restart."""
    global _REVOCATION_CACHE, _REVOCATION_CACHE_PATH
    with _REVOCATION_LOCK:
        _REVOCATION_CACHE = None
        _REVOCATION_CACHE_PATH = None


def get_revocations(hass=None) -> dict[str, float]:
    """Return ``{subject: revoked_at_ts}`` (lazily loaded from disk once per
    path so revocations survive HA restarts, #M2). Does not poison cache on
    transient read errors. Never raises."""
    global _REVOCATION_CACHE, _REVOCATION_CACHE_PATH
    import json
    import os
    try:
        path = _revocation_file(hass=hass)
    except Exception:
        return {}
    with _REVOCATION_LOCK:
        if _REVOCATION_CACHE is not None and _REVOCATION_CACHE_PATH == path:
            return dict(_REVOCATION_CACHE)
        loaded: dict[str, float] = {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                for k, v in raw.items():
                    try:
                        loaded[str(k)] = float(v)
                    except (TypeError, ValueError):
                        pass
            _REVOCATION_CACHE = loaded
            _REVOCATION_CACHE_PATH = path
            return dict(loaded)
        except FileNotFoundError:
            _REVOCATION_CACHE = {}
            _REVOCATION_CACHE_PATH = path
            return {}
        except Exception as exc:
            # Transient I/O or parse failure: do NOT poison the cache with {}.
            _LOGGER.debug("identity: revocation load failed: %s", exc)
            return {}


def revocation_cutoff(subject: str, hass=None) -> float:
    """Latest revocation timestamp for ``subject`` (including global ``*``)."""
    revs = get_revocations(hass=hass)
    key = "*" if subject == "*" else normalize(subject)
    return max(float(revs.get("*", 0.0) or 0.0), float(revs.get(key, 0.0) or 0.0))


def revoke_identity(subject: str, *, now: Optional[float] = None, hass=None) -> float:
    """Persistently revoke all assertions for ``subject`` (or ``*`` for all)
    asserted at or before ``now`` (#M2). Thread-safe atomic write via ``paths``."""
    global _REVOCATION_CACHE, _REVOCATION_CACHE_PATH
    import json
    import time as _t
    ts = float(now) if now is not None else _t.time()
    key = "*" if subject == "*" else normalize(subject)
    if not key:
        return ts
    path = _revocation_file(hass=hass)
    with _REVOCATION_LOCK:
        # Read current state under the lock (avoiding nested lock acquisition).
        if _REVOCATION_CACHE is not None and _REVOCATION_CACHE_PATH == path:
            revs = dict(_REVOCATION_CACHE)
        else:
            revs = {}
            try:
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        try:
                            revs[str(k)] = float(v)
                        except (TypeError, ValueError):
                            pass
            except Exception:
                pass
        revs[key] = max(ts, float(revs.get(key, 0.0) or 0.0))
        _REVOCATION_CACHE = revs
        _REVOCATION_CACHE_PATH = path
        try:
            from . import paths as _paths
            _paths.atomic_write_bytes(
                path,
                json.dumps(revs, sort_keys=True).encode("utf-8"),
            )
        except Exception as exc:
            _LOGGER.debug("identity: revocation persist failed: %s", exc)
        return revs[key]


def clear_revocations(hass=None) -> None:
    """Clear persisted revocations (for admin reset / tests)."""
    global _REVOCATION_CACHE, _REVOCATION_CACHE_PATH
    import os
    path = _revocation_file(hass=hass)
    with _REVOCATION_LOCK:
        _REVOCATION_CACHE = {}
        _REVOCATION_CACHE_PATH = path
        try:
            if os.path.isfile(path):
                os.remove(path)
        except Exception:
            pass


def _state_epoch(st) -> Optional[float]:
    """Return epoch seconds of a Home Assistant State's last_updated/last_changed."""
    for attr in ("last_updated", "last_changed"):
        dt = getattr(st, attr, None)
        if dt is not None and hasattr(dt, "timestamp"):
            try:
                return float(dt.timestamp())
            except Exception:
                pass
    return None


def _ha_user_subject(hass: HomeAssistant, user_id: Optional[str]) -> Optional[str]:
    """Map an authenticated HA ``context.user_id`` to a normalized ``person.*``
    subject, or None if unmapped. Never defaults to owner (#M2)."""
    if not user_id:
        return None
    uid = str(user_id).strip()
    if not uid:
        return None
    try:
        for st in hass.states.async_all("person"):
            attrs = getattr(st, "attributes", None) or {}
            if str(attrs.get("user_id") or "").strip() == uid:
                name = attrs.get("friendly_name") or st.entity_id.split(".", 1)[-1]
                norm = normalize(str(name))
                if norm:
                    return norm
    except Exception:
        pass
    return None


def _device_tracker_subject(hass: HomeAssistant, st) -> Optional[str]:
    """Extract normalized person subject from a ``device_tracker`` state via
    explicit person ownership or case-insensitive suffix stripping (#M2)."""
    attrs = getattr(st, "attributes", None) or {}
    owner = attrs.get("person") or _owner_from_tracker(hass, st.entity_id)
    if owner:
        norm = normalize(str(owner))
        if norm:
            return norm
    raw_who = str(attrs.get("friendly_name") or st.entity_id.split(".", 1)[-1])
    norm = normalize(raw_who)
    for suf in _DEVICE_SUFFIXES:
        if norm.endswith(suf) and len(norm) > len(suf):
            norm = norm[: -len(suf)]
            break
    return norm or None


def collect_assertions(
    hass: HomeAssistant,
    *,
    user_id: Optional[str] = None,
    device_id: Optional[str] = None,
    area_id: Optional[str] = None,
    now: Optional[float] = None,
    include_ambient: bool = True,
) -> list:
    """Collect standardized :class:`kernel.identity_fabric.IdentityAssertion`
    objects from every supported recognizer (HA session, camera/face,
    voice/voiceprint, fresh mobile/device proximity, explicit step-up PIN for
    already-asserted subjects, and presence-only signals) (#M2). Purely derived
    evidence — no biometric media.

    When ``include_ambient=False`` (e.g. WebSocket panel connections), only the
    authenticated HA session ``user_id`` assertion (plus any matching step-up
    PIN for that subject) is collected so ambient house signals cannot leak into
    or contest a panel user's identity."""
    import time as _t
    from .kernel import identity_fabric as F

    clock = float(now) if now is not None else _t.time()
    assertions: list = []

    # 1. Authenticated HA user session (conversation context.user_id / WS user)
    if user_id:
        subj = _ha_user_subject(hass, user_id)
        if subj:
            assertions.append(F.IdentityAssertion(
                subject=subj,
                source=F.SOURCE_TOKEN,
                authentication_method=F.METHOD_TOKEN,
                confidence=0.95,
                asserted_ts=clock,
                expires_ts=clock + _SESSION_ASSERTION_TTL,
                evidence=(f"ha_user:{user_id}",),
                scope=("session",),
            ))

    if include_ambient:
        # 2. Camera / face recognition (0..100 normalized to 0..1; skips restored=True)
        try:
            from . import recognition
            cache = getattr(recognition, "_RECOGNITION_CACHE", None) or {}
            for cam_eid, rec in list(cache.items()):
                if not isinstance(rec, dict) or rec.get("restored"):
                    continue
                raw_name = str(rec.get("name") or "").strip()
                if not raw_name or raw_name.lower() in ("unknown", "none", ""):
                    continue
                subj = normalize(raw_name)
                if not subj:
                    continue
                ts_dt = rec.get("ts")
                if ts_dt is not None and hasattr(ts_dt, "timestamp"):
                    from datetime import timezone as _tz
                    if getattr(ts_dt, "tzinfo", None) is None:
                        ts_epoch = ts_dt.replace(tzinfo=_tz.utc).timestamp()
                    else:
                        ts_epoch = ts_dt.timestamp()
                else:
                    ts_epoch = clock
                age = max(0.0, clock - ts_epoch)
                if age > _FACE_ASSERTION_TTL:
                    continue
                raw_conf = float(rec.get("confidence", 0.0) or 0.0)
                norm_conf = (raw_conf / 100.0) if raw_conf > 1.0 else raw_conf
                assertions.append(F.IdentityAssertion(
                    subject=subj,
                    source=F.SOURCE_CAMERA,
                    authentication_method=F.METHOD_FACE,
                    confidence=norm_conf,
                    asserted_ts=ts_epoch,
                    expires_ts=ts_epoch + _FACE_ASSERTION_TTL,
                    evidence=(f"camera:{cam_eid}",),
                    scope=("recognition",),
                ))
        except Exception as exc:
            _LOGGER.debug("identity: face assertion collect failed: %s", exc)

        # 3. Voice / voiceprint recognition (respects identity_voice_fingerprint gate)
        if _VOICE_PROVIDER is not None and _cfg("identity_voice_fingerprint", False):
            try:
                vmap = _VOICE_PROVIDER(hass, device_id) or {}
                for person, score in vmap.items():
                    subj = normalize(str(person))
                    if not subj:
                        continue
                    assertions.append(F.IdentityAssertion(
                        subject=subj,
                        source=F.SOURCE_VOICE,
                        authentication_method=F.METHOD_VOICEPRINT,
                        confidence=float(score or 0.0),
                        asserted_ts=clock,
                        expires_ts=clock + _VOICE_ASSERTION_TTL,
                        evidence=(f"voice:{device_id or 'local'}",),
                        scope=("voice",),
                    ))
            except Exception as exc:
                _LOGGER.debug("identity: voice assertion collect failed: %s", exc)

        # 4. Mobile / device proximity (strict freshness — stale trackers dropped)
        if area_id:
            try:
                area_norm = normalize(area_id)
                for st in hass.states.async_all("device_tracker"):
                    st_epoch = _state_epoch(st)
                    if st_epoch is None or (clock - st_epoch) > _DEVICE_ASSERTION_MAX_AGE:
                        continue
                    st_val = normalize(str(getattr(st, "state", "") or ""))
                    if st_val != area_norm:
                        continue
                    subj = _device_tracker_subject(hass, st)
                    if not subj:
                        continue
                    assertions.append(F.IdentityAssertion(
                        subject=subj,
                        source=F.SOURCE_MOBILE,
                        authentication_method=F.METHOD_DEVICE,
                        confidence=0.35,
                        asserted_ts=st_epoch,
                        expires_ts=st_epoch + _DEVICE_ASSERTION_MAX_AGE,
                        evidence=(f"device_tracker:{st.entity_id}",),
                        scope=("proximity",),
                    ))
            except Exception as exc:
                _LOGGER.debug("identity: device assertion collect failed: %s", exc)

        # 5. Presence-only signals (explicitly non-identifying: presence != identity)
        try:
            home = _home_people(hass)
            if home:
                assertions.append(F.presence_signal(
                    source=F.SOURCE_MOBILE,
                    confidence=1.0,
                    now=lambda: clock,
                    ttl=_DEVICE_ASSERTION_MAX_AGE,
                    evidence=(f"home_count:{len(home)}",),
                ))
        except Exception:
            pass

    # 6. Explicit step-up PIN proofs — ONLY attached for subjects already asserted
    # by a turn-local identifying signal (session, face, voice, or fresh device)
    # so one resident's live PIN can never impersonate or override another
    # resident or an unidentified guest (#M2).
    candidate_subjects = {
        a.subject for a in assertions if a.is_identifying() and a.subject
    }
    if candidate_subjects:
        try:
            from . import step_up_auth
            for subj in sorted(candidate_subjects):
                a = step_up_auth.emit_assertion(hass, subj, now=clock)
                if a is not None:
                    assertions.append(a)
        except Exception:
            pass

    return assertions


def resolve_assertions(
    hass: HomeAssistant,
    *,
    user_id: Optional[str] = None,
    device_id: Optional[str] = None,
    area_id: Optional[str] = None,
    now: Optional[float] = None,
    min_confidence: float = 0.6,
    contest_margin: float = 0.15,
    include_ambient: bool = True,
):
    """Collect standardized assertions from all recognizers and fold them
    through ``kernel.identity_fabric.resolve()`` with persisted revocations
    applied (#M2). Missing identity remains unestablished (never defaults to
    owner)."""
    import time as _t
    from .kernel import identity_fabric as F

    clock = float(now) if now is not None else _t.time()
    assertions = collect_assertions(
        hass, user_id=user_id, device_id=device_id, area_id=area_id,
        now=clock, include_ambient=include_ambient,
    )
    return F.resolve(
        assertions,
        now=clock,
        min_confidence=min_confidence,
        contest_margin=contest_margin,
        revoked_subjects=get_revocations(hass=hass),
    )
