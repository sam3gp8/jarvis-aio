"""Governance enforcement registry — the owner's control surface for every
kernel *enforce* kill-switch.

Each kernel capability walks the shadow → parity → enforce ladder behind a
module-level ``*_ENFORCE`` flag. Those flags are the single points at which the
kernel becomes authoritative — or, for the safety rungs that already ship ON,
the kill-switch that reverts instantly to observe-only. This module is a
*registry* over them so the panel's Governance tab can show each switch, explain
what flipping it does and what the fail-safe is, report its live value, and let
the owner persist an override — **without changing how any consumer reads its
own flag**.

Design (minimally invasive + behaviour-preserving):

* Each :class:`Switch` records the target ``module`` + ``attr``, the shipped
  ``default``, a human ``name`` / ``explanation``, a ``category`` — ``safety``
  for the governance rungs that ship ON (turning one OFF reverts to observe-only)
  vs ``capability`` for the owner-opt-in rungs that ship OFF — and its roadmap
  ``phase``.
* :func:`apply_overrides` runs once at boot: for each switch with a stored
  override it sets the target module's attribute to the stored bool; switches
  with no stored override keep their code default. With nothing stored (the
  shipped state) **nothing changes** — the owner's home behaves exactly as before
  until they toggle something.
* :func:`set_switch` persists an override and updates the live attribute, so a
  panel toggle takes effect at once and survives a restart.
* :func:`current` reports each switch's live value for the panel to render.

Pure-ish and defensive: no Home Assistant import, every target import / setattr
and every config read is guarded, and nothing here raises into a caller.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from importlib import import_module
from typing import Callable, List, Mapping, Optional

_LOGGER = logging.getLogger(__name__)

CATEGORY_SAFETY = "safety"          # ships ON; OFF reverts to observe-only
CATEGORY_CAPABILITY = "capability"  # ships OFF; owner opt-in makes kernel authoritative


@dataclass(frozen=True)
class Switch:
    """One governance enforce flag the owner can see and control."""

    key: str            # stable id used in config + the panel
    module: str         # package-relative module, e.g. "continuity"
    attr: str           # the flag attribute, e.g. "CONTINUITY_RESUME_ENFORCE"
    default: bool       # the shipped code default
    category: str       # CATEGORY_SAFETY | CATEGORY_CAPABILITY
    name: str
    explanation: str
    phase: str = ""
    # Optional legacy jarvis_config key this flag is ALSO read from, for flags whose
    # consumer reads ``module.attr OR jarvis_config[alias]`` (e.g. the autonomy rungs'
    # `_*_enforce_on()` helpers). When set, the registry treats that key as the shared
    # source of truth: live_value reflects the module attr OR the alias, set_switch
    # writes the alias too (so a pre-existing panel control on the same key stays in
    # sync), and current()/apply_overrides() source the override from it. None → the
    # flag is controlled by module.attr alone, exactly as before.
    config_alias: Optional[str] = None
    # True marks a switch the one-click "enable all ready & fail-safe shadows"
    # control may turn ON: an owner-opt-in CAPABILITY whose enforce path is
    # fail-open (a failure reverts to the legacy/incumbent behaviour) and whose
    # worst case is behaviour-identical or strictly-more-cautious — so bulk-
    # enabling it can never actuate something unsafe or lock anyone out. The two
    # capabilities that genuinely change behaviour or need setup — the autonomy
    # GRANT (graduated_autonomy) and the SECURITY step-up PIN tier
    # (assertion_authentication) — are deliberately NOT bulk_safe: they stay a
    # conscious per-switch decision. Safety kill-switches already ship ON, so
    # they are never bulk_safe either.
    bulk_safe: bool = False

    @property
    def config_key(self) -> str:
        """Namespaced jarvis_config key holding the owner's override (if any)."""
        return f"enforce_override__{self.key}"


# The live enforce flags, verified present in the code (not planned/future rungs).
_REGISTRY: List[Switch] = [
    # ── Owner opt-in capabilities (ship OFF; flipping ON makes the kernel the
    #    authority for that capability — behaviour-changing, your call) ──────────
    Switch(
        key="continuity_resume", module="continuity",
        attr="CONTINUITY_RESUME_ENFORCE", default=False, bulk_safe=True,
        category=CATEGORY_CAPABILITY, phase="I-B.4",
        name="Cognitive continuity resume",
        explanation=(
            "After a restart, resume from the cognitive snapshot — what JARVIS "
            "was thinking (intent, chosen plan, beliefs) — not just the goals it "
            "had committed to. OFF (default): commitment-only continuity. The boot "
            "resume-announce seam is wired and speaks a natural spoken line; turn "
            "it on with the separate 'cognitive_resume_announce' switch "
            "(CONTINUITY_RESUME_ANNOUNCE). With announce off, enabling this is "
            "silent — it only changes the resume line's source once spoken."),
    ),
    Switch(
        key="cognitive_resume_announce", module="continuity",
        attr="CONTINUITY_RESUME_ANNOUNCE", default=False,
        category=CATEGORY_CAPABILITY, phase="I-A.4",
        name="Speak the boot resume aloud",
        explanation=(
            "At startup, SPEAK the continuity resume line through your "
            "announcement speakers — JARVIS says, as a natural sentence, what it "
            "was in the middle of before the restart — instead of only logging "
            "it. OFF (default): silent, behaviour-identical to today. Pairs with "
            "'continuity_resume', which decides whether that spoken line is "
            "cognitive (what it was thinking) or commitment-only. Fail-safe: no "
            "snapshot, no speakers, or any error simply says nothing."),
    ),
    Switch(
        key="presence_follow", module="presence_follow",
        attr="PRESENCE_FOLLOW_ENFORCE", default=False, bulk_safe=True,
        category=CATEGORY_CAPABILITY, phase="AP-3",
        name="The house follows you",
        explanation=(
            "As an identified resident moves between rooms, move the media they "
            "were playing onto a speaker in the room they entered AND turn on that "
            "room's lights if they're off. OFF (default): JARVIS only logs what it "
            "WOULD do (shadow), actuating nothing. ON: it performs those steps "
            "through the actuator seam (play_media / light.turn_on). Needs "
            "`person_whereabouts`. Fail-safe: nothing playing, no target, or any "
            "error simply does nothing."),
    ),
    Switch(
        key="assertion_authentication", module="authority_bridge",
        attr="ASSERTION_AUTHENTICATION_ENFORCE", default=False,
        category=CATEGORY_CAPABILITY, phase="Trust-2",
        name="SECURITY needs step-up authentication",
        explanation=(
            "Require a deliberate step-up proof (a PIN — see the Step-up "
            "authentication card) before a SECURITY action (unlock, disarm) by a "
            "resident who is only passively recognised by face/voice. OFF (default): "
            "observe-only — the assertion-tier shadow just logs which actions WOULD "
            "be held. ON: such an action is held until that person authenticates. "
            "Only ever tightens, only SECURITY capabilities, and only when a PIN is "
            "actually configured for them — so it can never lock anyone out of a home "
            "that never set one up. Pairs with `step_up_pin`."),
    ),
    Switch(
        key="graduated_autonomy", module="cognitive_core",
        attr="GRADUATED_AUTONOMY_ENFORCE", default=False,
        category=CATEGORY_CAPABILITY, phase="N",
        name="Graduated autonomy — security never auto-acts",
        explanation=(
            "Let JARVIS carry out automations you've already approved enough times "
            "WITHOUT asking each time, governed by the kernel's graduated-autonomy "
            "ladder — where a SECURITY-class pattern (unlock, disarm, lockdown off) "
            "NEVER auto-acts and always falls back to asking. OFF (default): the "
            "legacy per-pattern grant decides. This is the same opt-in as the "
            "autonomy toggle in the main settings — flipping either reflects here. "
            "Fail-safe: any error leaves the legacy gate untouched."),
        config_alias="autonomy_enforce",
    ),
    Switch(
        key="contextual_autonomy", module="cognitive_core",
        attr="CONTEXTUAL_AUTONOMY_ENFORCE", default=False, bulk_safe=True,
        category=CATEGORY_CAPABILITY, phase="AC",
        name="Contextual autonomy — tighten in restrictive contexts",
        explanation=(
            "On top of graduated autonomy, let a restrictive context (e.g. a "
            "non-resident in the home) tighten an otherwise-autonomous convenience "
            "action back to ask-first. OFF (default): context doesn't tighten. "
            "Downward-only — it can only ever make JARVIS MORE cautious, never free "
            "it, and never loosens the graduated-autonomy ceiling. Fail-safe."),
        config_alias="contextual_autonomy_enforce",
    ),
    Switch(
        key="autonomy_earned", module="cognitive_core",
        attr="AUTONOMY_EARNED_ENFORCE", default=False, bulk_safe=True,
        category=CATEGORY_CAPABILITY, phase="Earned",
        name="Earned autonomy — trust is earned per capability",
        explanation=(
            "Require each capability to EARN the top autonomy rung from its verified "
            "track record: a granted convenience pattern whose capability hasn't "
            "proven itself (thin or mediocre outcomes) falls back to asking until it "
            "does. OFF (default): the grant alone decides. Downward-only — it can only "
            "WITHHOLD auto-action, never grant it; SECURITY is already withheld by the "
            "graduated ceiling, so this bites unproven SENSITIVE actuation. Recovery "
            "is automatic as clean outcomes accrue. Fail-safe."),
        config_alias="autonomy_earned_enforce",
    ),
    Switch(
        key="space_time", module="cognitive_core",
        attr="SPACE_TIME_ENFORCE", default=False, bulk_safe=True,
        category=CATEGORY_CAPABILITY, phase="Q",
        name="Spatial model owns breach-depth",
        explanation=(
            "Let the kernel's spatial model (areas, adjacency, floor plan) be the "
            "authoritative source of the intrusion investigation's breach-depth map "
            "— how far inward a motion is from the entry point — instead of the legacy "
            "residence graph. OFF (default): the legacy map is used. ON: the kernel "
            "map is used, but ONLY when it reproduces the legacy map exactly, so the "
            "safety behaviour is unchanged; any divergence or error falls back to the "
            "legacy map. It makes the kernel the authoritative producer without "
            "changing what the intrusion logic does — the first live path to read the "
            "space/time model. Fail-safe."),
        config_alias="space_time_enforce",
    ),
    # The four owner-opt-in enforce rungs below were built and tested (each with
    # its own `*_enforce` config key) but never joined this registry, so their
    # shadows ran with no way to promote them from the panel. None is bulk_safe:
    # each stays a per-switch decision, exactly like the autonomy grant.
    Switch(
        key="working_memory", module="output_gate",
        attr="WORKING_MEMORY_ENFORCE", default=False,
        category=CATEGORY_CAPABILITY, phase="K",
        name="Working memory quiets announcements",
        explanation=(
            "Let attention read the shared working set when deciding whether to "
            "speak: when the house is known to be asleep, a non-critical "
            "announcement the old gate would have let through is held back. OFF "
            "(default): the working-memory shadow only logs what it WOULD change. "
            "Tighten-only — it can only withhold, never surface; critical alerts "
            "always bypass it. Fail-safe: an empty working set or any error keeps "
            "the old decision."),
        config_alias="working_memory_enforce",
    ),
    Switch(
        key="identity_fabric", module="identity",
        attr="IDENTITY_FABRIC_ENFORCE", default=False,
        category=CATEGORY_CAPABILITY, phase="I½",
        name="Presence alone doesn't identify a person",
        explanation=(
            "Only a face or voiceprint establishes WHO someone is. ON: a 'known "
            "person' verdict that rests only on presence signals (sole occupant, "
            "home prior, room, phone proximity) becomes 'unknown' until a face "
            "or voice confirms it. OFF (default): the "
            "identity-fabric shadow only logs where it disagrees. More cautious, "
            "not looser — but households that rely on presence alone will be "
            "asked who they are more often. Fail-safe: any error keeps the old "
            "verdict."),
        config_alias="identity_fabric_enforce",
    ),
    Switch(
        key="environment", module="energy",
        attr="ENVIRONMENT_ENFORCE", default=False,
        category=CATEGORY_CAPABILITY, phase="X",
        name="Kernel decides when the home is over peak",
        explanation=(
            "Let the kernel's environment recommender decide whether the home is "
            "'over peak' when JARVIS considers a proactive energy offer, instead "
            "of the plain watts-over-threshold check. OFF (default): the "
            "environment shadow only logs where the two agree or differ. The "
            "existing guard still needs two or more sheddable loads before any "
            "offer is made. Fail-safe: missing readings or any error fall back to "
            "the threshold check."),
        config_alias="environment_enforce",
    ),
    Switch(
        key="cognitive_cycle", module="cognitive_core",
        attr="COGNITIVE_CYCLE_ENFORCE", default=False,
        category=CATEGORY_CAPABILITY, phase="J4",
        name="Proactive loop runs as the cognitive cycle",
        explanation=(
            "Make the proactive dispatch loop run through the kernel's "
            "perceive → interpret → decide → act → reflect cycle, whose decide "
            "step produces the ordered list of proactive actions. OFF (default): "
            "the legacy loop dispatches and the cycle shadow only records a "
            "trace. Non-safety (no intrusion, freeze or lockdown action goes "
            "through it). Fail-safe: any cycle error falls back to the legacy "
            "order, and each action still runs exactly once."),
    ),
    Switch(
        key="agency_orchestration", module="agent",
        attr="AGENCY_ORCHESTRATION_ENFORCE", default=True,
        category=CATEGORY_CAPABILITY, phase="O",
        name="Multi-agent orchestration",
        explanation=(
            "The kernel is the authority source for delegated sub-agents — it can "
            "only *narrow* a sub-agent's tools, never widen them, and vetoes a "
            "spawn it refuses. ON (enabled 8.159.0). Behaviour-identical today "
            "because JARVIS holds every capability, so the narrowing doesn't bite "
            "until its token is scoped; fail-safe = the incumbent tool set. Turn "
            "OFF to revert to the pre-kernel delegation path."),
    ),
    Switch(
        key="knowledge_graph", module="knowledge",
        attr="KNOWLEDGE_GRAPH_ENFORCE", default=True,
        category=CATEGORY_CAPABILITY, phase="T",
        name="Knowledge-graph recall",
        explanation=(
            "Serve the knowledge prompt block from the typed knowledge graph "
            "(entities + relations): the recalled facts are expanded one hop to "
            "pull in directly-related facts. ON (enabled 8.158.0, after the graph "
            "earned parity against flat recall). Fail-safe: any failure falls back "
            "to flat recall, so this only ADDS context. Turn OFF to revert to "
            "plain flat recall."),
    ),
    Switch(
        key="surfaces_consolidation", module="proactive_audio",
        attr="SURFACES_ENFORCE", default=True,
        category=CATEGORY_CAPABILITY, phase="AA",
        name="Same-room announcement consolidation",
        explanation=(
            "When a proactive announcement is for ONE room that has several "
            "speakers, say it once — on the single speaker the cross-surface "
            "arbiter picks — instead of once per speaker. A house-wide broadcast "
            "is never consolidated: it still reaches every speaker, including "
            "your chosen announcement speakers. ON (enabled 9.128.0). Fail-safe: "
            "a single speaker, a broadcast, or any error leaves the speaker list "
            "untouched. Turn OFF to go back to announcing on every speaker in "
            "the room."),
    ),
    # ── Live safety / governance rungs (ship ON; these are KILL-SWITCHES — turn
    #    one OFF only to revert that rung to observe-only in an emergency) ───────
    Switch(
        key="authority", module="authority_bridge",
        attr="AUTHORITY_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="G4",
        name="Capability authority",
        explanation=(
            "Enforce capability authority on actuating tools — the max-restriction "
            "belt, allowlist and kill-switch that stop an un-authorized action. ON "
            "(default) is the safe state; OFF reverts to parity (log-only) and "
            "removes that guard. Leave ON unless you are debugging."),
    ),
    Switch(
        key="agency_budget", module="actuation",
        attr="AGENCY_BUDGET_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="G1",
        name="Autonomy budget ceiling",
        explanation=(
            "Block autonomous actions that exceed the configured budget ceiling. "
            "ON (default) is the safe state; OFF reverts to shadow (log-only), so "
            "over-budget autonomous actions would no longer be blocked."),
    ),
    Switch(
        key="loop_detect", module="actuation",
        attr="LOOP_DETECT_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="G2",
        name="Loop / thrash suppression",
        explanation=(
            "Suppress thrashing or looping autonomous actuations (the same action "
            "firing repeatedly). ON (default) is the safe state; OFF reverts to "
            "shadow and such loops would no longer be suppressed."),
    ),
    Switch(
        key="safety_seam", module="actuation",
        attr="SAFETY_SEAM_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="H8",
        name="Safety actuator seam",
        explanation=(
            "Route safety-critical actuators through the policy-mode seam so the "
            "active mode's restrictions always apply. ON (default) is the safe "
            "state; OFF bypasses the seam for those actuators."),
    ),
    Switch(
        key="situation_autonomy_suppress", module="actuation",
        attr="SITUATION_AUTONOMY_SUPPRESS_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="H",
        name="Pause autonomy during a safety situation",
        explanation=(
            "While a security or safety situation (intrusion / hazard) is being "
            "handled, pause JARVIS's routine self-directed automations so they "
            "don't fire into or interfere with the response. ON (default) is the "
            "safe state; it only ever suppresses discretionary autonomy (never a "
            "user request or a safety response) and fails open. OFF lets routine "
            "autonomy run during an active incident."),
    ),
    Switch(
        key="hazard_situation", module="cognitive_core",
        attr="HAZARD_SITUATION_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="R2",
        name="Freeze-hazard verdict",
        explanation=(
            "Let the kernel own the freeze-hazard verdict (it fails TOWARD "
            "alerting) and remember an open freeze across a reload so a duplicate "
            "WARNING isn't re-announced after a restart. ON (default) is the safe "
            "state; OFF reverts to the legacy pure path."),
    ),
    Switch(
        key="intrusion_gate", module="cognitive_core",
        attr="INTRUSION_GATE_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="R3",
        name="Intrusion verdict",
        explanation=(
            "Let the kernel own the intrusion verdict used to arm/alert. ON "
            "(default) is the safe state; OFF reverts to the legacy path."),
    ),
    Switch(
        key="intrusion_situation", module="cognitive_core",
        attr="INTRUSION_SITUATION_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="R3c",
        name="Intrusion false-alarm memory",
        explanation=(
            "Honour a user 'false alarm' dismissal across a reload: the kernel "
            "situation store remembers a recently-dismissed intrusion so JARVIS "
            "does not immediately re-alarm on the same benign motion after a "
            "restart. ON (default) is the safe state and reduces false alarms — it "
            "only ADDS suppression (never misses a real intrusion) and fails safe. "
            "OFF reverts to the in-memory-only call-off window."),
    ),
    Switch(
        key="delivery_situation", module="package_monitor",
        attr="DELIVERY_SITUATION_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="R1",
        name="Delivery presence verdict",
        explanation=(
            "Let the kernel own per-camera delivery presence. ON (default) is the "
            "current behaviour; OFF reverts to the legacy per-camera flag."),
    ),
    Switch(
        key="memory_requester_scope", module="memory",
        attr="MEMORY_REQUESTER_SCOPE_ENFORCE", default=True,
        category=CATEGORY_SAFETY, phase="Privacy-1",
        name="Private memory recall",
        explanation=(
            "Scope transcript-memory recall to the person speaking: a resident's "
            "query surfaces only their own past conversations plus shared/untagged "
            "ones, never another identified resident's private transcripts. ON "
            "(default) is the safe state. OFF reverts to household-wide recall, "
            "where any speaker can retrieve anyone's stored conversation. Filters "
            "RETRIEVAL only — nothing is ever deleted — and memories with no "
            "resolved owner (legacy, or an unidentified speaker) stay shared, so "
            "single-user and shared-household setups see no change."),
    ),
]

_BY_KEY = {s.key: s for s in _REGISTRY}


def all_switches() -> List[Switch]:
    """The registry, in display order (capabilities first, then safety rungs)."""
    return list(_REGISTRY)


def bulk_safe_switches() -> List[Switch]:
    """The switches the one-click "enable all ready & fail-safe shadows" control
    may turn ON — every ``bulk_safe`` switch (see :class:`Switch.bulk_safe`).
    Deliberately excludes the autonomy GRANT and the SECURITY step-up tier, which
    stay a conscious per-switch decision."""
    return [s for s in _REGISTRY if s.bulk_safe]


def _resolve(module_name: str):
    """Import a target module by its package-relative name. Never raises."""
    try:
        return import_module(f".{module_name}", __package__)
    except Exception as exc:  # pragma: no cover - defensive
        _LOGGER.debug("enforcement: cannot import %s: %s", module_name, exc)
        return None


def _cfg_get(key: str, default=None):
    try:
        from . import jarvis_config
        return jarvis_config.get(key, default)
    except Exception:  # pragma: no cover - defensive
        return default


def _cfg_set(key: str, value) -> None:
    from . import jarvis_config
    jarvis_config.set(key, value)


def live_value(sw: Switch) -> bool:
    """The flag's current live value, or its code default if the module/attr can't be
    read. For a switch with a ``config_alias``, reflects the EFFECTIVE state the
    consumer sees — the module attribute OR the legacy config key — so the panel never
    shows OFF while the capability is on via the legacy key. Never raises."""
    mod = _resolve(sw.module)
    base = bool(getattr(mod, sw.attr, sw.default)) if mod is not None else bool(sw.default)
    if not base and sw.config_alias:
        alias = _cfg_get(sw.config_alias, None)
        if alias is not None:
            return bool(alias)
    return base


def current() -> List[dict]:
    """A panel-ready description of every switch: identity, explanation, the
    shipped default, the live value, and whether an override is stored."""
    out: List[dict] = []
    for sw in _REGISTRY:
        override = _cfg_get(sw.config_key, None)
        if override is None and sw.config_alias:
            override = _cfg_get(sw.config_alias, None)   # the legacy key counts as an override
        out.append({
            "key": sw.key,
            "name": sw.name,
            "explanation": sw.explanation,
            "category": sw.category,
            "phase": sw.phase,
            "default": bool(sw.default),
            "enabled": live_value(sw),
            "overridden": override is not None,
            "config_alias": sw.config_alias,
            "bulk_safe": bool(sw.bulk_safe),
        })
    return out


def apply_overrides() -> int:
    """Apply any stored owner overrides to the live flags (call once at boot).

    For each switch with a stored override, set the target module's attribute to
    the stored bool; switches with no override keep their code default. Returns
    how many overrides were applied. Never raises into the boot path — a single
    bad switch is skipped, the rest still apply.
    """
    applied = 0
    for sw in _REGISTRY:
        try:
            override = _cfg_get(sw.config_key, None)
            if override is None and sw.config_alias:
                override = _cfg_get(sw.config_alias, None)
            if override is None:
                continue
            mod = _resolve(sw.module)
            if mod is None:
                continue
            setattr(mod, sw.attr, bool(override))
            applied += 1
            _LOGGER.info(
                "JARVIS governance: %s = %s (owner override)",
                sw.attr, bool(override))
        except Exception as exc:  # pragma: no cover - defensive
            _LOGGER.debug("enforcement: skipping %s: %s", sw.key, exc)
    return applied


def set_switch(key: str, enabled: bool) -> Optional[dict]:
    """Persist an owner override for ``key`` and update the live flag at once.

    Returns the switch's refreshed :func:`current` entry, or None if the key is
    unknown. The write persists through ``jarvis_config`` (survives restarts) and
    sets the target module attribute so the change takes effect immediately.
    """
    sw = _BY_KEY.get(key)
    if sw is None:
        return None
    value = bool(enabled)
    _cfg_set(sw.config_key, value)
    if sw.config_alias:
        _cfg_set(sw.config_alias, value)    # keep the legacy key / its panel control in sync
    mod = _resolve(sw.module)
    if mod is not None:
        try:
            setattr(mod, sw.attr, value)
        except Exception as exc:  # pragma: no cover - defensive
            _LOGGER.debug("enforcement: set %s failed: %s", sw.attr, exc)
    _LOGGER.info("JARVIS governance: %s set to %s via panel", sw.attr, value)
    for entry in current():
        if entry["key"] == key:
            return entry
    return None


def enable_ready_shadows() -> dict:
    """Turn ON every ready & fail-safe shadow in one step (the panel's one-click
    control). Enables each :func:`bulk_safe_switches` entry that is currently OFF
    via :func:`set_switch` (so each change persists and takes effect at once), and
    never touches any other switch — in particular the autonomy GRANT
    (``graduated_autonomy``) and the SECURITY step-up tier
    (``assertion_authentication``) are left exactly as they are.

    Returns a summary the panel can show::

        {"enabled": [keys turned ON now],
         "already_on": [bulk-safe keys that were already enforcing],
         "excluded": [capability keys deliberately left for a per-switch decision]}

    Never raises — a single failing switch is skipped and the rest still apply.
    """
    enabled: List[str] = []
    already_on: List[str] = []
    for sw in bulk_safe_switches():
        try:
            if live_value(sw):
                already_on.append(sw.key)
                continue
            set_switch(sw.key, True)
            enabled.append(sw.key)
        except Exception as exc:  # pragma: no cover - defensive
            _LOGGER.debug("enable_ready_shadows: skipping %s: %s", sw.key, exc)
    excluded = [s.key for s in _REGISTRY
                if s.category == CATEGORY_CAPABILITY and not s.bulk_safe]
    _LOGGER.info(
        "JARVIS governance: enable-ready-shadows enabled=%s already_on=%s",
        enabled, already_on)
    return {"enabled": enabled, "already_on": already_on, "excluded": excluded}
