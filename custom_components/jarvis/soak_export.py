"""MCU soak-evidence export — assemble the certification soak file.

M23 (the MCU-GCR-002 final certification gate, née M12/M21) can only be *earned*
on real hardware: a multi-day continuous soak on supported HAOS with scripted
failure injection, driven until every one of the fourteen certification scenario
classes closes end-to-end, then the owner signs the report off. The runbook for
that soak lives in ``docs/M12_CERTIFICATION_READINESS.md``; the canonical classes
and the anti-inflation gate live in :mod:`custom_components.jarvis.kernel.certification`.

This module builds the **evidence file** the owner exports from the JARVIS panel
when a soak is under way or finished: one self-contained JSON artifact a reviewer
(or the owner, at sign-off) can read without a live session. It carries

* the soak window (how long this continuous run has been going),
* the live certification dashboard, enriched per class with whether an automated
  observer backs it and the exact physical-soak step the class still needs,
* the scripted failure-injection checklist the soak must drive to closure,
* a curated, metrics-only readiness snapshot, and
* a sign-off block: the honest gate (nothing certifies on a subset, nothing
  certifies before the hard-floor duration) plus blank owner-decision fields.

**Privacy contract.** The repo is public and the owner may share this file for
the sign-off, so it is metrics-only: the readiness snapshot is built from an
explicit allowlist of scalars and counts — never a raw config, log, or entity
registry — and the whole live half is then run through a scrubber that strips any
credential, entity id, phone number, email, or IP that could still slip in. No
person names, areas, or locations are ever read.

The report builder (:func:`build` and its helpers) is **pure**: no Home Assistant
import, no I/O, no clock — every timestamp and live value is handed in, so the
assembly is deterministic and unit-testable. :func:`async_build_soak_evidence`
is the thin Home-Assistant collector that gathers the curated live values, calls
the pure builder, and scrubs the result.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .kernel.certification import CLASSES

# ── schema + soak-duration targets (the runbook's "7-day soak, 72 h hard floor") ─
SCHEMA_VERSION = 1
ARTIFACT = "jarvis-soak-evidence"
HARD_FLOOR_HOURS = 72
RECOMMENDED_HOURS = 168  # 7 days

# The first ten canonical classes each have an honest live observer folded into
# the shared certification ledger; the last four (privacy, multimodal_handoff,
# hazard, optimization) have no automated closed-loop surface and close only under
# the owner's physical soak — see certification.py. Deriving the split from the
# canonical order keeps this honest if the suite ever grows.
_OBSERVED_CLASSES = frozenset(CLASSES[:10])

# Per class, the exact physical-soak step the class still needs to close live —
# mirrors the "Physical-soak step still needed" column of the M12 readiness
# runbook so the exported file carries the checklist a reviewer works from.
PHYSICAL_SOAK_STEPS: Dict[str, str] = {
    "conversational": "Real voice turn then reasoning then action then verified device result on supported HAOS",
    "proactive": "Real observation then grounded, non-duplicated suggestion then response",
    "long_horizon": "A real multi-day goal surviving at least one restart to completion",
    "delegation": "Live parent to child to result to synthesis under a real budget",
    "failure": "A real HA action failure then recovery, verified no blind retry",
    "security": "Ambiguous identity then deny or confirm live; drive shadow-vs-live disagreement to zero",
    "conflicting_priorities": "Live convenience-loses-to-safety on a real situation",
    "provider_failure": "Cloud or local model unavailable live then safe local degradation, measured",
    "cognitive_error": "Live bad belief then new evidence then corrected belief",
    "restart": "Real mid-agency restart then reconciliation then safe resume",
    "privacy": "Prove resident B cannot retrieve resident A protected data, live",
    "multimodal_handoff": "Voice to mobile or HUD or speaker: same interaction, no duplicate output, observed live",
    "hazard": "Critical sensor lifecycle persists through a restart, observed live",
    "optimization": "Safe tuning improves a real metric while forbidden settings stay unchanged",
}

# The scripted failure injections the soak must run (runbook, "The physical
# soak"). Each ships as a checklist row with result "pending"; the owner records
# the real outcome during the soak. Static and generic — carries no install data.
_FAILURE_INJECTIONS: Tuple[Dict[str, str], ...] = (
    {"id": "kill_local_model_mid_turn", "scenario_class": "provider_failure",
     "description": "Kill the local model mid-turn; confirm safe local degradation, then recovery."},
    {"id": "fail_ha_service_call", "scenario_class": "failure",
     "description": "Make a Home Assistant service call fail; confirm recovery with no blind retry."},
    {"id": "restart_mid_agency", "scenario_class": "restart",
     "description": "Restart Home Assistant mid-agency; confirm reconciliation and a safe resume."},
    {"id": "drop_a_provider", "scenario_class": "provider_failure",
     "description": "Drop a cloud or LLM provider; confirm the offline envelope holds without unsafe action."},
    {"id": "ambiguous_identity", "scenario_class": "security",
     "description": "Feed an ambiguous identity; confirm deny or confirm, never a silent allow."},
    {"id": "false_hazard_raise_dismiss", "scenario_class": "cognitive_error",
     "description": "Raise then dismiss a false hazard; confirm the mistaken belief corrects from new evidence."},
)

# status values a per-class entry can carry.
STATUS_CLOSED = "closed"                   # demonstrated closing the loop this window
STATUS_EXERCISED_OPEN = "exercised_open"   # observed, but no closed-loop pass yet
STATUS_UNPROVEN = "unproven"               # has an observer, but unobserved this window
STATUS_NEEDS_SOAK = "needs_soak"           # no automated surface — closes only under soak


# ── the pure report builder (no Home Assistant, no I/O, no clock) ────────────────

def failure_injections() -> List[Dict[str, Any]]:
    """The scripted failure-injection checklist, each row ``result="pending"``.
    A fresh list of fresh dicts per call (safe for the caller to annotate)."""
    return [dict(row, result="pending") for row in _FAILURE_INJECTIONS]


def class_status(*, exercised: bool, closed_loop: bool, has_observer: bool) -> str:
    """Derive one scenario class's soak status from its ledger state."""
    if closed_loop:
        return STATUS_CLOSED
    if exercised:
        return STATUS_EXERCISED_OPEN
    return STATUS_UNPROVEN if has_observer else STATUS_NEEDS_SOAK


def soak_window(now_ts: Optional[float], started_ts: Optional[float]) -> Dict[str, Any]:
    """Describe the continuous soak run from two wall-clock seconds handed in.

    ``started_ts`` is when this run began (reset on restart/reload); ``None`` or a
    non-positive value means "unknown". Durations are ``None`` when unknown, and
    the hard-floor / recommended checks read ``False`` rather than guess."""
    start = float(started_ts) if started_ts and started_ts > 0 else None
    now = float(now_ts) if now_ts and now_ts > 0 else None
    duration_s: Optional[float] = None
    if start is not None and now is not None and now >= start:
        duration_s = now - start
    hours = (duration_s / 3600.0) if duration_s is not None else None
    return {
        "started_ts": start,
        "now_ts": now,
        "duration_s": round(duration_s, 1) if duration_s is not None else None,
        "duration_hours": round(hours, 2) if hours is not None else None,
        "hard_floor_hours": HARD_FLOOR_HOURS,
        "recommended_hours": RECOMMENDED_HOURS,
        "meets_hard_floor": bool(hours is not None and hours >= HARD_FLOOR_HOURS),
        "meets_recommended": bool(hours is not None and hours >= RECOMMENDED_HOURS),
        "note": ("Continuous run since the last Home Assistant restart or "
                 "integration reload; a restart resets this window."),
    }


def _class_rows(certification: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Index a certification dashboard dict by class name. Tolerates the two
    shapes the live dashboard can take: a ``results`` list of per-class dicts, or
    just the ``exercised`` / ``closed`` name lists."""
    rows: Dict[str, Dict[str, Any]] = {}
    results = certification.get("results")
    if isinstance(results, list):
        for r in results:
            if isinstance(r, Mapping) and r.get("scenario") in CLASSES:
                rows[str(r["scenario"])] = {
                    "exercised": bool(r.get("exercised")),
                    "closed_loop": bool(r.get("closed_loop")),
                    "note": str(r.get("note") or ""),
                }
    exercised = {str(c) for c in (certification.get("exercised") or [])}
    closed = {str(c) for c in (certification.get("closed") or [])}
    for c in CLASSES:
        row = rows.setdefault(c, {"exercised": False, "closed_loop": False, "note": ""})
        row["exercised"] = bool(row["exercised"] or c in exercised or c in closed)
        row["closed_loop"] = bool(row["closed_loop"] or c in closed)
    return rows


def enrich_classes(certification: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The fourteen required classes, each annotated with whether an automated
    observer backs it, its live ledger state, the physical-soak step it still
    needs, and a derived soak status — in canonical order."""
    rows = _class_rows(certification)
    out: List[Dict[str, Any]] = []
    for c in CLASSES:
        row = rows[c]
        has_obs = c in _OBSERVED_CLASSES
        out.append({
            "scenario": c,
            "required": True,
            "has_automated_observer": has_obs,
            "exercised": row["exercised"],
            "closed_loop": row["closed_loop"],
            "note": row["note"],
            "physical_soak_step": PHYSICAL_SOAK_STEPS.get(c, ""),
            "status": class_status(exercised=row["exercised"],
                                   closed_loop=row["closed_loop"],
                                   has_observer=has_obs),
        })
    return out


def sign_off_gate(certification: Mapping[str, Any],
                  window: Mapping[str, Any]) -> Dict[str, Any]:
    """The honest certification gate: what still blocks owner sign-off.

    A report cannot be ``ready_for_owner_review`` until EVERY required class has
    closed its loop (the anti-inflation core of M12 — no verdict on a subset) AND
    the soak has met its hard-floor duration. ``is_certified`` mirrors the
    certification kernel; this adds the duration bar the file is exported to
    evidence. The owner decision fields stay blank for the owner to fill."""
    closed = {str(c) for c in (certification.get("closed") or [])}
    required = len(CLASSES)
    closed_count = len(closed & set(CLASSES))
    all_closed = closed_count == required
    meets_floor = bool(window.get("meets_hard_floor"))
    blocking: List[str] = []
    if not all_closed:
        missing = [c for c in CLASSES if c not in closed]
        blocking.append(
            f"{required - closed_count} of {required} scenario class(es) have not "
            f"closed their loop: {', '.join(missing)}")
    if not meets_floor:
        blocking.append(
            f"the soak has not yet met the {HARD_FLOOR_HOURS}h hard-floor duration")
    return {
        "is_certified": bool(certification.get("is_certified")),
        "all_classes_closed": all_closed,
        "closed_count": closed_count,
        "required_count": required,
        "meets_hard_floor": meets_floor,
        "ready_for_owner_review": all_closed and meets_floor,
        "blocking": blocking,
    }


def build(*, generated_at: str, integration_version: Optional[str],
          ha_version: Optional[str], now_ts: Optional[float],
          window_started_ts: Optional[float], observations: Optional[int],
          certification: Optional[Mapping[str, Any]],
          readiness: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Assemble the complete soak-evidence artifact from already-curated inputs.

    ``certification`` is a certification dashboard dict (``CertificationReport`` /
    ``CertificationLedger`` ``.to_dict()``); ``readiness`` is a metrics-only
    snapshot the caller has already reduced and scrubbed. Pure: all timestamps and
    live values are handed in."""
    cert = dict(certification or {})
    window = soak_window(now_ts, window_started_ts)
    return {
        "artifact": ARTIFACT,
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "about": ("MCU certification soak evidence for JARVIS AIO. Metrics-only and "
                  "credential- and PII-scrubbed so it is safe to share for the M23 "
                  "certification sign-off. Not a certificate: read the sign-off gate."),
        "integration_version": integration_version,
        "ha_version": ha_version,
        "soak_window": window,
        "observations": int(observations) if isinstance(observations, (int, float)) else 0,
        "certification": {
            "is_certified": bool(cert.get("is_certified")),
            "coverage": cert.get("coverage"),
            "closed_loop_rate": cert.get("closed_loop_rate"),
            "required_classes": len(CLASSES),
            "exercised": list(cert.get("exercised") or []),
            "closed": list(cert.get("closed") or []),
            "missing": list(cert.get("missing") or list(CLASSES)),
            "classes": enrich_classes(cert),
        },
        "failure_injection": failure_injections(),
        "readiness": dict(readiness or {}),
        "sign_off": {
            "gate": sign_off_gate(cert, window),
            "decision": None,
            "approved_by": None,
            "approved_at": None,
            "notes": None,
        },
        "privacy": {
            "scrubbed": True,
            "contains_entity_ids": False,
            "contains_personal_data": False,
            "note": ("Readiness is metrics-only: no entity IDs, person names, areas, "
                     "locations, or phone numbers. Share freely for sign-off."),
        },
    }


# ── live-value scrubbers (defense-in-depth over the curated readiness) ───────────

# HA entity domains — redact "<domain>.<object_id>" so an entity id can never ride
# into a shared file through a live value. Anchored on a real domain so ordinary
# dotted prose ("sign_off.gate") is left intact.
_ENTITY_DOMAINS = (
    "light|switch|sensor|binary_sensor|media_player|camera|climate|cover|lock|person|"
    "device_tracker|fan|vacuum|alarm_control_panel|scene|script|automation|input_boolean|"
    "input_number|input_select|input_text|input_datetime|input_button|number|select|button|"
    "update|tts|stt|notify|group|zone|weather|todo|timer|event|image|siren|humidifier|"
    "water_heater|remote|valve|text|date|time|datetime|conversation|assist_satellite|"
    "calendar|air_quality|sun|lawn_mower|wake_word"
)
_ENTITY_RE = re.compile(rf"\b(?:{_ENTITY_DOMAINS})\.[a-z0-9_]+\b", re.I)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)\+?\d[\d\-\s().]{7,}\d(?!\d)")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def _strip_identifiers(text: str) -> str:
    """Redact entity ids, emails, phone numbers, and IPv4 addresses from a live
    string. A belt over the already-curated readiness, so it rarely fires."""
    out = _ENTITY_RE.sub("**ENTITY**", text)
    out = _EMAIL_RE.sub("**EMAIL**", out)
    out = _IPV4_RE.sub("**IP**", out)
    out = _PHONE_RE.sub("**NUMBER**", out)
    return out


def _scrub_live(obj):
    """Recursively scrub inline credentials (reusing the diagnostics scrubber) and
    any entity id / email / phone / IP from every string in a curated live value.
    Never raises; on any fault returns the value untouched."""
    try:
        from .diagnostics import _scrub_secrets_in_text
    except Exception:  # pragma: no cover - diagnostics always importable in-app
        _scrub_secrets_in_text = lambda s: s  # noqa: E731
    def _walk(o):
        if isinstance(o, str):
            return _strip_identifiers(_scrub_secrets_in_text(o))
        if isinstance(o, dict):
            return {k: _walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [_walk(v) for v in o]
        return o
    try:
        return _walk(obj)
    except Exception:
        return obj


# ── curated readiness collectors (metrics only; no entity ids / names / places) ──

_CLOUD_HINTS = ("gpt", "gemini", "claude", "sonnet", "opus", "haiku", "groq",
                "openai", "anthropic", "mistral", "grok", "cohere", "deepseek")


def _locality_split(by_model: Mapping[str, Any]) -> Dict[str, int]:
    """Classify per-model call counts into local vs cloud WITHOUT keeping any model
    name. A colon-tagged name (``model:tag``) is a local Ollama model; a name
    matching a known cloud family is cloud; anything else counts as local (the
    local-first baseline)."""
    local = cloud = 0
    for name, stats in (by_model or {}).items():
        try:
            calls = int(stats.get("calls", 0)) if isinstance(stats, Mapping) else 0
        except Exception:
            calls = 0
        nl = str(name).lower()
        is_cloud = (":" not in nl) and any(h in nl for h in _CLOUD_HINTS)
        if is_cloud:
            cloud += calls
        else:
            local += calls
    return {"local_calls": local, "cloud_calls": cloud}


def _curate_parity(summary: Any) -> Dict[str, Any]:
    """Keep only scalar numbers and numeric count-maps (by_tier / by_capability /
    assertion-tier counts) from the authority-parity summary; drop any list,
    recent-mismatch, or per-entity key that could name a device."""
    if not isinstance(summary, Mapping):
        return {}
    out: Dict[str, Any] = {}
    for k, v in summary.items():
        kl = str(k).lower()
        if any(bad in kl for bad in ("mismatch", "recent", "example", "sample", "entity")):
            continue
        if isinstance(v, (int, float, bool)) or v is None:
            out[k] = v
        elif isinstance(v, Mapping):
            if v and all(isinstance(x, (int, float)) for x in v.values()):
                out[k] = dict(v)
            else:
                nested = _curate_parity(v)
                if nested:
                    out[k] = nested
    return out


def _turn_aggregate(records: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """Aggregate the recent turn-timing ring into count, median / p90 / max total
    seconds, deadline-hit count, and a by-mode tally. Timings only — the per-turn
    ``served_by`` (which can be a model tag) is dropped."""
    totals = [float(r.get("total_s")) for r in records
              if isinstance(r.get("total_s"), (int, float))]

    def _pct(p: float) -> Optional[float]:
        if not totals:
            return None
        s = sorted(totals)
        i = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
        return round(s[i], 3)

    by_mode: Dict[str, int] = {}
    for r in records:
        m = str(r.get("mode") or "unknown")
        by_mode[m] = by_mode.get(m, 0) + 1
    return {
        "count": len(totals),
        "median_s": _pct(50),
        "p90_s": _pct(90),
        "max_s": round(max(totals), 3) if totals else None,
        "deadline_hits": sum(1 for r in records if r.get("deadline_hit")),
        "by_mode": by_mode,
    }


def _curate_token(hass) -> Dict[str, Any]:
    """Durable + session token telemetry reduced to counts and locality, with no
    model names (collapsed to a count + a local/cloud split) and no per-request
    correlation ids."""
    out: Dict[str, Any] = {}
    try:
        from . import token_store
        pb = token_store.persisted_breakdown(hass)
    except Exception:
        pb = {}
    if pb:
        bm = pb.get("by_model") or {}
        out["lifetime"] = pb.get("lifetime") or {}
        out["by_tier"] = pb.get("by_tier") or {}
        out["day_count"] = pb.get("day_count")
        out["models"] = len(bm)
        out["locality"] = _locality_split(bm)
    try:
        from . import llm_provider
        tb = llm_provider.telemetry_breakdown()
    except Exception:
        tb = {}
    if tb:
        sess: Dict[str, Any] = {}
        for k, v in tb.items():
            if isinstance(v, (int, float, bool)):
                sess[k] = v
            elif k in ("overall", "totals", "by_tier") and isinstance(v, Mapping):
                sess[k] = dict(v)
            elif k == "by_model" and isinstance(v, Mapping):
                sess["models"] = len(v)
                sess["locality"] = _locality_split(v)
        if sess:
            out["session"] = sess
    return out


async def _curated_readiness(hass) -> Dict[str, Any]:
    """Gather the soak-readiness signals the M12 runbook calls out, each reduced to
    non-identifying scalars/counts. Every collector is best-effort — a fault in one
    records an error marker and never sinks the export."""
    out: Dict[str, Any] = {}

    # Platform scale — entity total + per-domain counts (domains are generic;
    # no entity ids).
    try:
        from collections import Counter
        counts: Counter = Counter()
        for st in hass.states.async_all():
            counts[st.entity_id.split(".", 1)[0]] += 1
        out["platform"] = {
            "entity_total": sum(counts.values()),
            "entity_domain_counts": dict(counts),
        }
    except Exception as exc:
        out["platform_error"] = str(exc)[:200]

    # Core-service health — status per service only (drop detail/base/entity).
    try:
        from .diagnostics import run_service_health
        sh = await run_service_health(hass)
        out["service_health"] = {
            "overall": sh.get("overall"),
            "summary": sh.get("summary"),
            "services": [{"name": s.get("name"), "key": s.get("key"),
                          "status": s.get("status")}
                         for s in (sh.get("services") or [])],
        }
    except Exception as exc:
        out["service_health_error"] = str(exc)[:200]

    # Connectivity circuit breaker — pure scalars already.
    try:
        from . import connectivity
        out["connectivity"] = connectivity.status()
    except Exception as exc:
        out["connectivity_error"] = str(exc)[:200]

    # Authority parity (security class) — enforce state + agreement tally, curated.
    try:
        from . import authority_bridge as _ab
        out["authority_parity"] = {
            "enforce_on": bool(getattr(_ab, "AUTHORITY_ENFORCE", False)),
            "enforced_capabilities": sorted(_ab.AUTHORITY_ENFORCE_CAPABILITIES),
            "tally": _curate_parity(_ab.parity_summary(hass)),
        }
    except Exception as exc:
        out["authority_parity_error"] = str(exc)[:200]

    # Turn latency — the resolved deadlines + an aggregate over the recent ring.
    try:
        from . import turn_budget, jarvis_config
        cfg = jarvis_config.get_all()
        out["turn_latency"] = {
            "voice_deadline_s": turn_budget.resolve_deadline_s(cfg, True),
            "longform_deadline_s": turn_budget.resolve_deadline_s(cfg, False),
            "aggregate": _turn_aggregate(turn_budget.recent(limit=200)),
        }
    except Exception as exc:
        out["turn_latency_error"] = str(exc)[:200]

    # Token telemetry — counts + locality (provider_failure / optimization signal).
    try:
        out["token_telemetry"] = _curate_token(hass)
    except Exception as exc:
        out["token_telemetry_error"] = str(exc)[:200]

    return out


def _manifest_version() -> Optional[str]:
    """Read the integration's manifest version (blocking file read — call via an
    executor from the async collector)."""
    try:
        import json
        import pathlib
        p = pathlib.Path(__file__).resolve().parent / "manifest.json"
        return json.loads(p.read_text(encoding="utf-8")).get("version")
    except Exception:
        return None


async def async_build_soak_evidence(hass, entry=None) -> Dict[str, Any]:
    """Build the full soak-evidence artifact for a live install (panel export).

    Gathers the live certification dashboard + a curated, scrubbed readiness
    snapshot, then hands them to the pure :func:`build`. Defensive throughout: a
    collector fault degrades a section, it never fails the export."""
    import time

    now_ts = time.time()
    try:
        from homeassistant.util import dt as dt_util
        generated_at = dt_util.utcnow().isoformat()
    except Exception:
        from datetime import datetime, timezone
        generated_at = datetime.now(timezone.utc).isoformat()

    try:
        from homeassistant.const import __version__ as ha_version
    except Exception:
        ha_version = None

    integration_version = await hass.async_add_executor_job(_manifest_version)

    # Soak-window anchor: when this continuous run began (set at setup; reset on a
    # restart). Honest "unknown" when absent rather than a guessed start.
    window_started_ts = None
    try:
        from .const import DOMAIN
        window_started_ts = (hass.data.get(DOMAIN) or {}).get("_boot_ts")
    except Exception:
        window_started_ts = None

    # Live certification dashboard (read-only) + its observation count.
    certification: Dict[str, Any] = {}
    observations = 0
    try:
        from . import cognitive_core
        certification = cognitive_core.certification_report() or {}
        observations = certification.get("observations", 0)
    except Exception:
        certification = {}

    readiness = await _curated_readiness(hass)

    # Scrub the live halves (certification notes + readiness) before assembly; the
    # static envelope build() adds is author-controlled and left intact.
    certification = _scrub_live(certification)
    readiness = _scrub_live(readiness)

    return build(
        generated_at=generated_at,
        integration_version=integration_version,
        ha_version=ha_version,
        now_ts=now_ts,
        window_started_ts=window_started_ts,
        observations=observations,
        certification=certification,
        readiness=readiness,
    )
