"""MCU Phase D (D2): mirror the in-home freeze hazard into kernel.situation.

The `SafetyManager._check_freeze` path is the only in-home hazard JARVIS tracks
with a genuine lifecycle (warning → critical → cleared). This module mirrors that
lifecycle into a kernel `Situation` (``kind="hazard"``, ``subject="freeze"``) so
the generalised state machine tracks hazards alongside intrusion — and, like the
intrusion mirror (D1), *verifies* the kernel situation agrees with the freeze
verdict (``_record_parity``).

PARITY, log-only: the SafetyManager freeze path stays authoritative and its
alerts are unchanged. Everything here is best-effort — a mirror failure is
swallowed and never affects freeze alerting. Nothing here is flipped to
authoritative; that would be an owner-gated step and is deliberately not taken.

(Smoke / CO / water-leak hazards are *not* detected by JARVIS today, so there is
nothing to mirror for them — this module covers the freeze lifecycle that exists,
and no new detection is invented.)
"""
from __future__ import annotations

import logging
from typing import Optional

from .paths import config_path_str

_LOGGER = logging.getLogger(__name__)

_mgr = None                               # lazily-built kernel.SituationManager
_freeze_situation_id: Optional[str] = None   # current open freeze episode, if any
_last_parity: Optional[dict] = None          # most recent parity comparison (tests)
_last_verdict_parity: Optional[dict] = None  # R2a freeze-verdict parity (tests)


def record_freeze_verdict_parity(temp_f: Optional[float], legacy_verdict: str, *,
                                 warn_f: float, critical_f: float) -> str:
    """MCU Phase R (R2a) — freeze decision-parity. Compute the kernel's pure
    threshold verdict for ``temp_f`` and compare it against the live
    SafetyManager's inline threshold category (``legacy_verdict``), logging any
    divergence. LOG-ONLY — the legacy threshold still drives the alert. This earns
    the kernel the right to *own* the freeze verdict (the flip, R2b) only once the
    two agree on real readings. Returns the kernel verdict (for the caller/tests).
    """
    global _last_verdict_parity
    from .kernel.situation import freeze_verdict
    kernel_verdict = freeze_verdict(temp_f, warn_f=warn_f, critical_f=critical_f)
    agree = (kernel_verdict == legacy_verdict)
    _last_verdict_parity = {
        "temp_f": temp_f, "legacy": legacy_verdict, "kernel": kernel_verdict,
        "agree": agree,
    }
    if agree:
        _LOGGER.debug("freeze verdict parity OK: %s @ %s°F", legacy_verdict, temp_f)
    else:
        _LOGGER.warning(
            "freeze verdict parity DIVERGENCE: legacy=%r kernel=%r @ %s°F",
            legacy_verdict, kernel_verdict, temp_f)
    return kernel_verdict

# Lifecycle rank: the kernel situation must have reached AT LEAST the stage the
# freeze verdict implies. (Values mirror kernel.situation's state constants.)
_STAGE_RANK = {"possible": 1, "investigating": 2, "confirmed": 3,
               "response": 4, "benign": 4, "resolved": 5}
# Minimum kernel-situation rank expected for each freeze verdict.
_EXPECTED_RANK = {"warning": 2, "critical": 3, "cleared": 5}


def _get_manager(hass):
    global _mgr
    if _mgr is None:
        from .kernel import SituationManager
        _mgr = SituationManager(
            config_path_str("jarvis", "situations.db", hass=hass))
    return _mgr


_lifecycle_mgr = None   # lazily-built HazardLifecycleManager (M8/M17 lifecycle API)


def _get_lifecycle_manager(hass):
    """The durable hazard LIFECYCLE manager — ``report_reading`` / ``acknowledge``
    / ``active_hazards`` for smoke/CO/gas/water (M8+M17).

    This is DISTINCT from ``_get_manager`` above, which returns the bare
    ``SituationManager`` the freeze-mirror parity path uses (``open`` /
    ``transition`` / ``get`` / ``open_situations``). The lifecycle methods live
    ONLY on ``HazardLifecycleManager``; calling them on a bare ``SituationManager``
    raises ``AttributeError`` (which the hazard-watch / ack-check / owner-ack call
    sites silently swallow) — so the hazard escalation ladder never armed and
    acknowledgement no-op'd. The hazard watcher, the escalation ack-check and the
    owner-acknowledge path must therefore go through THIS accessor. Both managers
    share the same ``situations.db`` so freeze and smoke/CO/gas/water episodes live
    in one store."""
    global _lifecycle_mgr
    if _lifecycle_mgr is None:
        _lifecycle_mgr = HazardLifecycleManager(
            config_path_str("jarvis", "situations.db", hass=hass))
    return _lifecycle_mgr


# ── Durable freeze de-duplication (MCU Phase R, R2c — situation enforce) ─────────
# The in-memory ``_freeze_warned`` / ``_last_freeze_alert`` guards are lost on a
# reload / restart, so a freeze that was already announced before the restart
# could re-fire its WARNING. The durable fix: the warning/critical lifecycle is
# already an open kernel ``hazard`` episode (opened by ``mirror_freeze_sync`` and
# resolved on ``cleared``); this reads that lifecycle state back so the consumer
# (``cognitive_core._check_freeze``, behind ``HAZARD_SITUATION_ENFORCE``) can
# suppress a *duplicate* warning across the reload. A genuine consumer of the
# situation lifecycle — this is what earns the ``situation`` cell its enforce.
# CRITICAL is never suppressed by this (it fails toward alerting); the read is
# fail-safe (a ``None`` / error leaves the warning free to fire).
def kernel_freeze_active_sync(hass):
    """Durable view: is there an OPEN (non-terminal) freeze ``hazard`` episode in
    the kernel situation store? ``True`` / ``False``, or ``None`` when the store
    can't be read (the caller falls back to the in-memory guards, never
    over-suppresses). SYNC — SQLite read, run via the executor."""
    try:
        mgr = _get_manager(hass)
        for sit in mgr.open_situations("hazard"):
            if sit.subject == "freeze":
                return True
        return False
    except Exception:   # pragma: no cover - defensive, fall back to in-memory
        return None


def _record_parity(mgr, action: str, episode_id: Optional[str]) -> None:
    """Compare the kernel situation's resulting state against the freeze verdict
    and record/log agreement. Log-only: never affects freeze handling."""
    global _last_parity
    expected = _EXPECTED_RANK.get(action)
    if expected is None or episode_id is None:
        return
    try:
        sit = mgr.get(episode_id)
    except Exception:
        sit = None
    actual_state = sit.state if sit is not None else None
    actual_rank = _STAGE_RANK.get(actual_state, 0)
    agree = actual_rank >= expected
    _last_parity = {
        "action": action, "episode_id": episode_id,
        "expected_rank": expected, "actual_state": actual_state,
        "actual_rank": actual_rank, "agree": agree,
    }
    if agree:
        _LOGGER.debug("freeze situation parity OK: verdict %r → kernel %r",
                      action, actual_state)
    else:
        _LOGGER.warning(
            "freeze situation parity DIVERGENCE: verdict %r but kernel "
            "situation is %r (episode %s)", action, actual_state, episode_id)


def mirror_freeze_sync(hass, action: str, reading: Optional[str] = None) -> None:
    """Mirror one freeze lifecycle event into kernel.situation.

    ``action`` ∈ {``warning``, ``critical``, ``cleared``}. SYNC — run via the
    executor (SQLite I/O). Best-effort: never raises into the caller."""
    global _freeze_situation_id
    try:
        from .kernel import situation as S
        mgr = _get_manager(hass)
        cur = mgr.get(_freeze_situation_id) if _freeze_situation_id else None
        episode_id: Optional[str] = None

        if action == "warning":
            if cur is None or cur.terminal:
                sit = mgr.open("hazard", subject="freeze",
                               data={"reading": reading})
                _freeze_situation_id = sit.id
                mgr.transition(sit.id, S.INVESTIGATING, reason="freeze warning")
            elif cur.state == S.POSSIBLE:
                mgr.transition(cur.id, S.INVESTIGATING, reason="freeze warning")
            episode_id = _freeze_situation_id

        elif action == "critical":
            if cur is None or cur.terminal:
                sit = mgr.open("hazard", subject="freeze",
                               data={"reading": reading})
                _freeze_situation_id = sit.id
                cur = mgr.transition(sit.id, S.INVESTIGATING, reason="freeze critical")
            if cur.state == S.POSSIBLE:
                cur = mgr.transition(cur.id, S.INVESTIGATING, reason="freeze critical")
            if cur.state == S.INVESTIGATING:
                mgr.transition(cur.id, S.CONFIRMED, reason="freeze critical")
            episode_id = _freeze_situation_id

        elif action == "cleared":
            if cur is not None and not cur.terminal:
                episode_id = cur.id
                mgr.transition(cur.id, S.RESOLVED, reason="temperature recovered")
            _freeze_situation_id = None

        # Parity (log-only): verify the kernel situation agrees with the verdict.
        _record_parity(mgr, action, episode_id)
        # D4: publish the transition as a canonical JarvisEvent (parity — it
        # enters the stream + ledger; no consumer reacts yet). Best-effort.
        if episode_id:
            sit_after = mgr.get(episode_id)
            if sit_after is not None:
                from . import events
                events.publish_situation(hass, sit_after, action=action)
    except Exception as exc:
        _LOGGER.debug("hazard: freeze situation mirror failed (%s): %s", action, exc)


# ── M8 Full Multi-Hazard Lifecycle (smoke, CO, gas, water, freeze) ──────────
# Persists across restarts in situations.db and operates 100% deterministically
# with ZERO LLM dependency. Certified HA/physical alarms remain authoritative;
# JARVIS alerts are explicitly supplementary.

SUPPORTED_HAZARDS = frozenset({"smoke", "co", "gas", "water", "freeze"})


class HazardLifecycleManager:
    """Durable, offline-safe hazard lifecycle manager for smoke, CO, gas,
    water, and freeze sensors backed by ``kernel.situation.SituationManager``
    (#M8). Survives restart without losing active/acknowledged/recurrence state
    and requires no LLM providers."""

    def __init__(self, db_path: str) -> None:
        from .kernel.situation import SituationManager
        self._db_path = str(db_path)
        self._mgr = SituationManager(self._db_path)

    def _subject(self, hazard_kind: str, sensor_id: str) -> str:
        hk = str(hazard_kind or "").strip().lower()
        sid = str(sensor_id or "default").strip().lower()
        return f"{hk}:{sid}"

    def _find_open(self, subject: str):
        for sit in self._mgr.open_situations("hazard"):
            if sit.subject == subject:
                return sit
        return None

    def _prior_resolved_count(self, subject: str) -> int:
        from .kernel import situation as S
        return sum(
            1 for sit in self._mgr.recent("hazard")
            if sit.subject == subject and sit.state == S.RESOLVED
        )

    def report_reading(
        self,
        hazard_kind: str,
        sensor_id: str,
        *,
        active: bool,
        critical: bool = False,
        unavailable: bool = False,
        stale: bool = False,
        reading: Optional[str] = None,
    ) -> dict:
        """Process one sensor reading through detection → confirmation →
        escalation → resolution → recurrence, handling deduplication and
        stale/unavailable sensors without ever silently clearing an active
        hazard (#M8)."""
        from .kernel import situation as S
        hk = str(hazard_kind or "").strip().lower()
        if hk not in SUPPORTED_HAZARDS:
            raise ValueError(f"unsupported hazard kind: {hazard_kind!r}")
        subj = self._subject(hk, sensor_id)
        cur = self._find_open(subj)

        base = {
            "hazard_kind": hk,
            "sensor_id": sensor_id,
            "subject": subj,
            "authoritative_source": "ha_certified_alarm",
            "jarvis_role": "supplementary",
            "llm_required": False,
        }

        # Stale or unavailable sensor: NEVER silently clear an active hazard.
        if unavailable or stale:
            reason = "sensor_unavailable" if unavailable else "sensor_stale"
            if cur is not None:
                return {
                    **base,
                    "episode_id": cur.id,
                    "state": cur.state,
                    "alert_emitted": False,
                    "deduplicated": True,
                    "sensor_degraded": True,
                    "degraded_reason": reason,
                    "acknowledged": bool(cur.data.get("acknowledged", False)),
                    "recurrence": bool(cur.data.get("recurrence", False)),
                    "message": f"{hk} sensor {sensor_id} is {reason}; existing hazard episode kept open",
                }
            return {
                **base,
                "episode_id": None,
                "state": "degraded_sensor",
                "alert_emitted": True,
                "deduplicated": False,
                "sensor_degraded": True,
                "degraded_reason": reason,
                "acknowledged": False,
                "recurrence": False,
                "message": f"{hk} sensor {sensor_id} is {reason} (supplementary warning)",
            }

        if active:
            if cur is None:
                prior = self._prior_resolved_count(subj)
                is_rec = prior > 0
                sit = self._mgr.open(
                    "hazard",
                    subject=subj,
                    data={
                        "hazard_kind": hk,
                        "sensor_id": sensor_id,
                        "reading": reading,
                        "acknowledged": False,
                        "recurrence": is_rec,
                        "recurrence_count": prior,
                        "authoritative_source": "ha_certified_alarm",
                    },
                )
                sit = self._mgr.transition(sit.id, S.INVESTIGATING, reason=f"{hk} detected")
                if critical:
                    sit = self._mgr.transition(sit.id, S.CONFIRMED, reason=f"{hk} critical")
                return {
                    **base,
                    "episode_id": sit.id,
                    "state": sit.state,
                    "alert_emitted": True,
                    "deduplicated": False,
                    "sensor_degraded": False,
                    "acknowledged": False,
                    "recurrence": is_rec,
                    "recurrence_count": prior,
                    "message": f"{hk.upper()} hazard {'recurred' if is_rec else 'detected'} on {sensor_id}",
                }
            # Existing open episode: escalate if critical and not yet confirmed, else deduplicate.
            escalated = False
            if critical and cur.state in (S.POSSIBLE, S.INVESTIGATING):
                if cur.state == S.POSSIBLE:
                    cur = self._mgr.transition(cur.id, S.INVESTIGATING, reason=f"{hk} escalating")
                cur = self._mgr.transition(cur.id, S.CONFIRMED, reason=f"{hk} escalated to critical")
                escalated = True
            return {
                **base,
                "episode_id": cur.id,
                "state": cur.state,
                "alert_emitted": escalated,
                "deduplicated": not escalated,
                "sensor_degraded": False,
                "acknowledged": bool(cur.data.get("acknowledged", False)),
                "recurrence": bool(cur.data.get("recurrence", False)),
                "recurrence_count": int(cur.data.get("recurrence_count", 0)),
                "message": (
                    f"{hk.upper()} hazard escalated on {sensor_id}"
                    if escalated else f"{hk.upper()} hazard already active (deduplicated)"
                ),
            }

        # Active == False and sensor healthy → resolve open episode if present.
        if cur is not None:
            resolved = self._mgr.transition(cur.id, S.RESOLVED, reason=f"{hk} sensor cleared")
            return {
                **base,
                "episode_id": resolved.id,
                "state": resolved.state,
                "alert_emitted": True,
                "deduplicated": False,
                "sensor_degraded": False,
                "acknowledged": bool(cur.data.get("acknowledged", False)),
                "recurrence": bool(cur.data.get("recurrence", False)),
                "message": f"{hk.upper()} hazard resolved on {sensor_id}",
            }
        return {
            **base,
            "episode_id": None,
            "state": S.RESOLVED,
            "alert_emitted": False,
            "deduplicated": True,
            "sensor_degraded": False,
            "acknowledged": False,
            "recurrence": False,
            "message": f"{hk} sensor {sensor_id} normal",
        }

    def acknowledge(self, hazard_kind: str, sensor_id: str, *, by: str = "owner") -> dict:
        """Record owner acknowledgement durably WITHOUT resolving the physical hazard (#M8)."""
        from .kernel import situation as S
        subj = self._subject(hazard_kind, sensor_id)
        cur = self._find_open(subj)
        if cur is None:
            return {"ok": False, "reason": "no open hazard episode", "subject": subj}
        # Record durable acknowledgement in situation data by transitioning / updating evidence.
        # Transition INVESTIGATING -> CONFIRMED -> RESPONSE if needed, or append durable ack event.
        if cur.state == S.POSSIBLE:
            cur = self._mgr.transition(cur.id, S.INVESTIGATING, reason=f"acknowledged by {by}")
        if cur.state == S.INVESTIGATING:
            cur = self._mgr.transition(cur.id, S.CONFIRMED, reason=f"acknowledged by {by}")
        if cur.state == S.CONFIRMED:
            cur = self._mgr.transition(cur.id, S.RESPONSE, reason=f"acknowledged by {by}")
        # Persist acknowledged flag in situation data via persistence update.
        import json
        import time as _time
        from .kernel import persistence as _pers
        new_data = dict(cur.data or {})
        new_data["acknowledged"] = True
        new_data["acknowledged_by"] = str(by or "owner")
        with _pers.transaction(self._db_path) as conn:
            conn.execute(
                "UPDATE situations SET data = ?, updated_ts = ? WHERE id = ?",
                (json.dumps(new_data, sort_keys=True, default=str), _time.time(), cur.id),
            )
        return {
            "ok": True,
            "episode_id": cur.id,
            "subject": subj,
            "state": cur.state,
            "acknowledged": True,
            "acknowledged_by": str(by or "owner"),
        }

    def active_hazards(self) -> list:
        """Return all open hazard episodes (persisted across restarts)."""
        return [
            {
                "episode_id": s.id,
                "subject": s.subject,
                "state": s.state,
                "acknowledged": bool(s.data.get("acknowledged", False)),
                "hazard_kind": s.data.get("hazard_kind", ""),
                "sensor_id": s.data.get("sensor_id", ""),
            }
            for s in self._mgr.open_situations("hazard")
        ]

