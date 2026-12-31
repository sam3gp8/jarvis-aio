"""
JARVIS — Intrusion snapshots & false-alarm call-off (v6.68.0).

Two additions to the existing SafetyManager intrusion flow:

  1. Snapshot: when an intrusion is confirmed on camera, grab a still from that
     camera and make it available with the alert — so the notification can show
     WHO/what triggered it, and the panel can display it.

  2. Call-off: let the user declare a false alarm. dismiss_intrusion() clears the
     active investigation, suppresses further escalation for a cooldown, and
     records the false alarm so repeated benign triggers can be learned from.

Snapshots are written privately under ``<config>/jarvis/intrusion_snaps``
(NOT under ``www/``, so they are never served unauthenticated at ``/local``)
and served via the authenticated ``/api/jarvis/intrusion_snapshot/{filename}``
view (signed for mobile push notifications) and the ``jarvis/intrusion_snapshot``
websocket command for the panel (#751). Everything here is defensive and never
raises to the caller.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import os
import re
import time
import json
from pathlib import Path
from typing import Optional

from .paths import config_path, config_path_str, has_hass_config_path

_LOGGER = logging.getLogger(__name__)

# Private snapshot dir outside www/ (#751); served only behind HA auth.
SNAPSHOT_DIR = config_path_str("jarvis", "intrusion_snaps")
_DEFAULT_SNAPSHOT_DIR = SNAPSHOT_DIR
SNAPSHOT_URL_BASE = "/api/jarvis/intrusion_snapshot"
_SAFE_SNAPSHOT_RE = re.compile(r"^[a-zA-Z0-9_-]+\.jpg$")
_MAX_SNAPSHOTS = 40           # keep the last N, prune older


def _snapshot_dir(hass=None) -> str:
    """Resolve the private intrusion-snapshot directory dynamically (after
    ``paths.set_config_dir_from_hass`` on non-``/config`` installs), while
    still honoring test monkeypatches to ``SNAPSHOT_DIR``."""
    if SNAPSHOT_DIR != _DEFAULT_SNAPSHOT_DIR:
        return SNAPSHOT_DIR
    from . import paths as _paths
    return _paths.config_path_str("jarvis", "intrusion_snaps", hass=hass)

# Call-off state (module-level; the investigation itself lives in SafetyManager)
_called_off_until = 0.0       # suppress escalation until this ts
_CALLOFF_COOLDOWN = 600.0     # 10 min quiet after a false-alarm call-off
_acknowledged_ts = 0.0        # user said "I see it, stand by" (not a false alarm)
_ACK_WINDOW = 300.0           # an acknowledgement holds the auto-escalation this long
_last_snapshot: dict = {}     # {path, url, camera, ts} of the most recent capture
_false_alarms: list = []      # recent {ts, camera, area} for learning
_last_decision_id: Optional[int] = None  # decision_record row id of the latest intrusion
_decision_generation = 0
_last_gate_parity: Optional[dict] = None  # R3a intrusion entry-gate parity (tests)
_pending_decision_generations: set[int] = set()
_dismissed_decision_generations: set[int] = set()


def record_gate_parity(legacy_open: bool, *, away: bool, qualifying_motion: bool,
                       require_corroboration: bool, alarm_armed: bool,
                       open_entry: bool, residents_tracked_home: bool = False,
                       sleeping: bool = False):
    """MCU Phase R (R3a/R3b) — intrusion entry-gate decision-parity. Compute the
    kernel's pure gate verdict (``kernel.situation.intrusion_gate``) and compare
    it against the live SafetyManager's inline decision to open a possible-
    intrusion investigation (``legacy_open``), logging any divergence.

    As of R3b the kernel gate is authoritative *and stricter* — it adds a
    residents-tracked-home veto — so a logged divergence here is now the expected,
    desired outcome (the kernel declines to open an investigation the legacy
    precondition would have opened on a tracked-home resident). Best-effort;
    returns the kernel verdict (or ``None`` on failure)."""
    global _last_gate_parity
    try:
        from .kernel.situation import intrusion_gate
        kernel_open = intrusion_gate(
            away=away, qualifying_motion=qualifying_motion,
            require_corroboration=require_corroboration,
            alarm_armed=alarm_armed, open_entry=open_entry,
            residents_tracked_home=residents_tracked_home, sleeping=sleeping)
    except Exception as exc:   # pragma: no cover - defensive
        _LOGGER.debug("intrusion gate parity compute failed: %s", exc)
        return None
    agree = (kernel_open == bool(legacy_open))
    _last_gate_parity = {
        "legacy_open": bool(legacy_open), "kernel_open": kernel_open,
        "agree": agree, "away": away, "qualifying_motion": qualifying_motion,
        "require_corroboration": require_corroboration,
        "alarm_armed": alarm_armed, "open_entry": open_entry,
        "residents_tracked_home": residents_tracked_home, "sleeping": sleeping,
    }
    if agree:
        _LOGGER.debug("intrusion gate parity OK: open=%s", legacy_open)
    else:
        _LOGGER.warning(
            "intrusion gate parity DIVERGENCE: legacy_open=%s kernel_open=%s "
            "(away=%s motion=%s corrob=%s armed=%s entry=%s)",
            legacy_open, kernel_open, away, qualifying_motion,
            require_corroboration, alarm_armed, open_entry)
    return kernel_open

# ── Kernel situation mirror (Phase 3 → MCU Phase D/D1, PARITY, log-only) ─────────
# The intrusion lifecycle is mirrored into kernel.situation ALONGSIDE the existing
# authoritative path, so the generalised state machine can be proven to track the
# same episodes before anything flips onto it. Entirely best-effort: a mirror
# failure never affects intrusion handling. Lifecycle mapping:
#   investigating → open + INVESTIGATING   confirmed  → CONFIRMED
#   unresolved    → RESOLVED               dismissed  → BENIGN → RESOLVED
#
# D1 earns *parity* (not just shadow): after each mirrored event, the kernel
# situation's resulting state is compared against what the legacy intrusion
# verdict implies and the agreement is recorded + logged (``_record_parity``). A
# divergence (verdict says confirmed but the kernel situation lags) is logged at
# WARNING so a mirror bug is visible. Still LOG-ONLY and owner-gated: nothing
# here is authoritative — the legacy SafetyManager path owns the intrusion
# decision. Flipping the kernel situation to authoritative is a separate,
# owner-approved step and is deliberately NOT taken here.
_situation_mgr = None            # lazily-built kernel.SituationManager
_situation_id: Optional[str] = None   # the current open intrusion situation, if any
_last_parity: Optional[dict] = None   # most recent parity comparison (observability/tests)

# Lifecycle rank: the kernel situation must have reached AT LEAST the stage the
# legacy verdict implies. (Values mirror kernel.situation's state constants.)
_STAGE_RANK = {"possible": 1, "investigating": 2, "confirmed": 3,
               "response": 4, "benign": 4, "resolved": 5}
# Minimum kernel-situation rank expected for each legacy intrusion verdict.
_EXPECTED_RANK = {"investigating": 2, "confirmed": 3, "unresolved": 5,
                  "dismissed": 5}


def _record_parity(mgr, action: str, episode_id: Optional[str]) -> None:
    """Compare the kernel situation's resulting state against the legacy verdict
    and record/log agreement. Log-only: never affects intrusion handling.

    Agreement = the kernel situation reached at least the lifecycle stage the
    verdict implies (monotonic ranks). A verdict with no open episode to compare
    (e.g. a dismiss with nothing active) is simply not scored."""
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
        _LOGGER.debug("intrusion situation parity OK: verdict %r → kernel %r",
                      action, actual_state)
    else:
        _LOGGER.warning(
            "intrusion situation parity DIVERGENCE: verdict %r but kernel "
            "situation is %r (episode %s)", action, actual_state, episode_id)


def _get_situation_manager(hass):
    global _situation_mgr
    if _situation_mgr is None:
        from .kernel import SituationManager
        _situation_mgr = SituationManager(
            config_path_str("jarvis", "situations.db", hass=hass))
    return _situation_mgr


# ── Durable false-alarm suppression (MCU Phase R, R3c — situation enforce) ───────
# The in-memory call-off window (``_called_off_until``) is lost on a reload /
# restart, so a user who just said "false alarm" could be re-alarmed on the same
# benign motion the moment JARVIS reloads. The durable fix: a dismissal already
# drives the kernel situation to BENIGN (the ``dismissed`` branch of
# ``_mirror_situation_sync``); this reads that lifecycle state back so the
# suppression survives the reload. A genuine *consumer* of the situation
# lifecycle, not just the mirror — this is what earns the ``situation`` cell its
# enforce. The consumer (``cognitive_core._check_intrusion``, behind
# ``INTRUSION_SITUATION_ENFORCE``) is ADDITIVE and fail-safe: a ``None`` / error
# read suppresses nothing, so it can only reduce false alarms, never miss a real
# intrusion.
def kernel_calloff_active_sync(hass, now: Optional[float] = None):
    """Durable view of the false-alarm call-off: did an intrusion episode reach
    BENIGN (a user false-alarm dismissal) within the call-off cooldown?

    Reads the kernel situation store (via :meth:`SituationManager.recent`, which
    includes the just-resolved episode) so a dismissal survives a reload. Returns
    ``True`` / ``False``, or ``None`` when the store can't be read — the caller
    treats ``None`` as "no durable opinion" and falls back to the in-memory
    window, never as a reason to over-suppress. SYNC — SQLite read, run via the
    executor."""
    try:
        from .kernel import situation as S
        mgr = _get_situation_manager(hass)
        t = time.time() if now is None else float(now)
        cutoff = t - _CALLOFF_COOLDOWN
        for sit in mgr.recent("intrusion", since_ts=cutoff):
            for step in sit.history:
                # BENIGN is only ever reached via the ``dismissed`` branch, so a
                # recent BENIGN step IS a recent user false-alarm call-off.
                if step.get("to") == S.BENIGN:
                    try:
                        step_ts = float(step.get("ts") or 0.0)
                    except (TypeError, ValueError):
                        continue
                    if (t - step_ts) < _CALLOFF_COOLDOWN:
                        return True
        return False
    except Exception:   # pragma: no cover - defensive, fall back to in-memory
        return None


def _mirror_situation_sync(hass, action: str, *, reason: str = "",
                           breach_area: Optional[str] = None,
                           camera: Optional[str] = None) -> None:
    """Mirror one intrusion lifecycle event into kernel.situation.

    SYNC — run via the executor (it does SQLite I/O). Best-effort: never raises
    into the caller. Tracks the current episode in ``_situation_id``.
    """
    global _situation_id
    try:
        from .kernel import situation as S
        mgr = _get_situation_manager(hass)
        cur = mgr.get(_situation_id) if _situation_id else None
        episode_id: Optional[str] = None   # the situation this verdict acted on

        if action == "investigating":
            if cur is None or cur.terminal:
                sit = mgr.open("intrusion", subject=(breach_area or camera),
                               location=breach_area, data={"reason": reason})
                _situation_id = sit.id
                mgr.transition(sit.id, S.INVESTIGATING, reason=reason or "investigating")
            elif cur.state == S.POSSIBLE:
                mgr.transition(cur.id, S.INVESTIGATING, reason=reason or "investigating")
            # already INVESTIGATING/CONFIRMED → nothing to do
            episode_id = _situation_id

        elif action == "confirmed":
            if cur is None or cur.terminal:
                sit = mgr.open("intrusion", subject=(breach_area or camera),
                               location=breach_area)
                _situation_id = sit.id
                cur = mgr.transition(sit.id, S.INVESTIGATING, reason="confirmed")
            if cur.state == S.POSSIBLE:
                cur = mgr.transition(cur.id, S.INVESTIGATING, reason="confirmed")
            if cur.state == S.INVESTIGATING:
                mgr.transition(cur.id, S.CONFIRMED, reason=reason or "confirmed")
            episode_id = _situation_id

        elif action == "unresolved":
            if cur is not None and not cur.terminal:
                episode_id = cur.id
                mgr.transition(cur.id, S.RESOLVED, reason=reason or "unresolved")
            _situation_id = None

        elif action == "dismissed":
            if cur is not None and not cur.terminal:
                episode_id = cur.id
                if cur.state in (S.POSSIBLE, S.INVESTIGATING, S.CONFIRMED):
                    _prior = cur.state
                    cur = mgr.transition(cur.id, S.BENIGN, reason=reason or "false alarm")
                    # Phase AE (cognitive_error — bad belief → observation →
                    # correction): a live intrusion belief (possible / investigating
                    # / confirmed) is corrected by an observation (a false-alarm
                    # dismissal) to BENIGN. That is the cognitive-error scenario,
                    # closed loop and reconstructable from the situation ledger.
                    # Observe-only; never affects the transition.
                    try:
                        from . import cognitive_core
                        from .kernel import certification as CERT
                        cognitive_core.certification_observe(
                            CERT.COGNITIVE_ERROR, closed_loop=True,
                            note=f"intrusion belief {_prior}->benign (false alarm)")
                    except Exception:  # pragma: no cover - defensive, observe-only
                        pass
                if not cur.terminal:
                    mgr.transition(cur.id, S.RESOLVED, reason="false alarm")
            _situation_id = None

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
        _LOGGER.debug("intrusion: situation mirror failed (%s): %s", action, exc)


def begin_decision_generation() -> int:
    """Start a fresh intrusion decision cycle and invalidate stale record IDs."""
    global _decision_generation, _last_decision_id
    _decision_generation += 1
    _last_decision_id = None
    _pending_decision_generations.add(_decision_generation)
    return _decision_generation


def clear_pending_generation(generation: int) -> None:
    """Clear a decision generation after its producer exits or is cancelled."""
    _pending_decision_generations.discard(generation)


# ── Decision-record outcome capture (feeds Judgment calibration) ──────────────
# The intrusion decision record is judged from the real signals the investigation
# already produces, so the confidence-vs-correctness calibration has data instead
# of staying empty:
#
#   * a user false-alarm call-off           → "wrong"       (_persist_dismissal)
#   * a low-confidence ping that cleared to  → "unnecessary" (persist_benign)
#     nothing with no escalation (noise)
#   * a CONFIRMED intrusion the user did NOT → "good"        (settle-window below)
#     call off within the settle window
#
# Why "good" is DEFERRED: a false alarm can only be known once the user disputes
# it, and a call-off can arrive after the alarm. So a confirmed intrusion is only
# scored "good" once INTRUSION_CONFIRM_SETTLE_S has passed with no call-off. The
# outcome write is exactly-once / unjudged-only (decision_record.set_outcome),
# so a call-off within the window marks "wrong" FIRST and the deferred "good"
# then no-ops — the user's dispute always wins. In-memory + best-effort: a reload
# drops a pending confirmation, leaving the record unjudged (a fail-safe UNDER-
# count of "good", never a miscount). None of this changes intrusion DETECTION.
INTRUSION_CONFIRM_SETTLE_S = _CALLOFF_COOLDOWN   # 10 min, matches the call-off window
_pending_confirmations: dict[int, float] = {}    # decision_id -> confirmed_ts


def last_decision_id() -> Optional[int]:
    """The decision_record row id of the current/last intrusion, or None."""
    return _last_decision_id


def has_pending_confirmations() -> bool:
    """Whether any confirmed-intrusion "good" outcome is waiting to settle. Lets
    the caller skip the executor hop on the common (empty) tick."""
    return bool(_pending_confirmations)


def note_confirmed_decision(decision_id: Optional[int],
                            now: Optional[float] = None) -> None:
    """Record that THIS intrusion decision escalated to a confirmed alarm, queuing
    a deferred "good" outcome (see INTRUSION_CONFIRM_SETTLE_S). In-memory only —
    writes nothing here and never raises."""
    if decision_id is None:
        return
    try:
        _pending_confirmations[int(decision_id)] = (
            now if now is not None else time.time())
    except Exception:
        pass


def flush_confirmation_outcomes(now: Optional[float] = None,
                                db_path: Optional[str] = None) -> int:
    """Write the deferred "good" outcome for every confirmed intrusion whose
    settle window has elapsed and that was never called off (still unjudged).
    Returns how many were marked. Cheap and safe to call every monitoring tick;
    never raises."""
    if not _pending_confirmations:
        return 0
    t = now if now is not None else time.time()
    try:
        from . import decision_record
    except Exception:
        return 0
    marked = 0
    for did, cts in list(_pending_confirmations.items()):
        if t - cts < INTRUSION_CONFIRM_SETTLE_S:
            continue
        _pending_confirmations.pop(did, None)
        try:
            if decision_record.set_outcome(
                    did, "good", "intrusion_confirmed", db_path=db_path):
                marked += 1
        except Exception:
            pass
    return marked


def persist_benign(decision_id: Optional[int],
                   db_path: Optional[str] = None) -> bool:
    """A low-confidence intrusion ping that cleared to nothing with no escalation
    was noise → score its decision record "unnecessary". Best-effort and
    unjudged-only, so a prior call-off's "wrong" stands; also drops any pending
    confirmation for it. Never raises."""
    if decision_id is None:
        return False
    try:
        did = int(decision_id)
    except Exception:
        return False
    _pending_confirmations.pop(did, None)
    try:
        from . import decision_record
        return decision_record.set_outcome(
            did, "unnecessary", "intrusion_benign", db_path=db_path)
    except Exception:
        return False


def acknowledge(reason: str = "") -> dict:
    """User acknowledges the alert ('I see it', 'I'm looking', 'standby') WITHOUT
    declaring it a false alarm. This holds the no-response auto-escalation for a
    window — the user is handling it — but does NOT suppress evidence-based
    escalation (if a person appears on camera, JARVIS still alerts). Never
    raises."""
    global _acknowledged_ts
    _acknowledged_ts = time.time()
    _LOGGER.info("JARVIS: intrusion acknowledged by user%s — holding auto-escalation",
                 f" ({reason})" if reason else "")
    return {"ok": True, "held_seconds": int(_ACK_WINDOW)}


def is_acknowledged() -> bool:
    """Whether a recent user acknowledgement is holding the no-response timeout."""
    return (time.time() - _acknowledged_ts) < _ACK_WINDOW


def snapshot_path(filename: str, hass=None) -> Optional[str]:
    """Resolve an intrusion snapshot filename inside the private snapshot dir,
    or None if invalid, outside the snapshot dir, or missing (#751)."""
    if not filename or not isinstance(filename, str):
        return None
    if not _SAFE_SNAPSHOT_RE.match(filename):
        return None
    try:
        snap_dir = _snapshot_dir(hass=hass)
        base_real = os.path.realpath(snap_dir)
        cand_real = os.path.realpath(os.path.join(snap_dir, filename))
        if os.path.commonpath([base_real, cand_real]) == base_real and os.path.isfile(cand_real):
            return cand_real
    except Exception:
        pass
    return None


def _read_snapshot_bytes(filename: str, hass=None) -> Optional[bytes]:
    """Resolve and read an intrusion snapshot file. Executor-only; never raises."""
    path = snapshot_path(filename, hass=hass)
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            raw = f.read()
        return raw or None
    except Exception:
        return None


def migrate_legacy_www_snapshots(hass=None) -> int:
    """Move any legacy intrusion snapshots out of ``<config>/www/jarvis/intrusion``
    into ``<config>/jarvis/intrusion_snaps`` and remove empty legacy directories
    so ``/local/jarvis/`` is no longer exposed (#751, M1). Refuses symlinks so
    a symlink under ``www/`` cannot pull external files into private storage.
    Executor-only; never raises."""
    moved = 0
    try:
        from . import paths as _paths
        legacy_dir = _paths.config_path_str("www", "jarvis", "intrusion", hass=hass)
        if os.path.islink(legacy_dir) or not os.path.isdir(legacy_dir):
            return 0
        private_dir = _paths.config_path_str("jarvis", "intrusion_snaps", hass=hass)
        os.makedirs(private_dir, exist_ok=True)
        legacy_real = os.path.realpath(legacy_dir)
        for fname in list(os.listdir(legacy_dir)):
            src = os.path.join(legacy_dir, fname)
            if os.path.islink(src) or not os.path.isfile(src):
                continue
            if os.path.commonpath([legacy_real, os.path.realpath(src)]) != legacy_real:
                continue
            if _SAFE_SNAPSHOT_RE.match(fname):
                dst = os.path.join(private_dir, fname)
                try:
                    if not os.path.exists(dst) and not os.path.islink(dst):
                        _paths.safe_move_file(src, dst)
                    else:
                        os.remove(src)
                    moved += 1
                except Exception:
                    pass
        for d in (legacy_dir, os.path.dirname(legacy_dir)):
            try:
                if not os.path.islink(d) and os.path.isdir(d):
                    leftover = os.listdir(d)
                    if not leftover:
                        os.rmdir(d)
                    else:
                        _LOGGER.debug(
                            "legacy intrusion snapshot dir %s not empty after migration (%d item(s))",
                            d, len(leftover),
                        )
            except Exception:
                pass
    except Exception as exc:
        _LOGGER.debug("legacy intrusion snapshot migration note: %s", exc)
    return moved


def purge_old_snapshots(max_age_days: int, hass=None) -> int:
    """Delete private intrusion snapshots in ``intrusion_snaps/`` older than
    ``max_age_days`` by mtime, skipping symlinks, and clear ``_last_snapshot``
    if its file was purged (M1 retention). ``max_age_days <= 0`` is a no-op.
    Executor-only; never raises."""
    global _last_snapshot
    try:
        days = int(max_age_days)
    except (TypeError, ValueError):
        return 0
    if days <= 0:
        return 0
    removed = 0
    try:
        snap_dir = _snapshot_dir(hass=hass)
        if os.path.islink(snap_dir) or not os.path.isdir(snap_dir):
            return 0
        base_real = os.path.realpath(snap_dir)
        cutoff = time.time() - (days * 86400.0)
        removed_paths: set[str] = set()
        for fname in list(os.listdir(snap_dir)):
            if not _SAFE_SNAPSHOT_RE.match(fname):
                continue
            p = os.path.join(snap_dir, fname)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            real_p = os.path.realpath(p)
            if os.path.commonpath([base_real, real_p]) != base_real:
                continue
            try:
                if os.path.getmtime(p) < cutoff:
                    os.remove(p)
                    removed += 1
                    removed_paths.add(p)
                    removed_paths.add(real_p)
            except Exception:
                pass
        if removed_paths and _last_snapshot:
            lp = _last_snapshot.get("path")
            if lp and (lp in removed_paths or os.path.realpath(lp) in removed_paths):
                _last_snapshot = {}
    except Exception as exc:
        _LOGGER.debug("intrusion snapshot retention purge note: %s", exc)
    return removed


def build_snapshot_view_class():
    """Return the authenticated ``HomeAssistantView`` class serving private
    intrusion snapshots at ``/api/jarvis/intrusion_snapshot/{filename}`` (#751).
    Signed paths from ``async_sign_path`` are authenticated automatically by
    Home Assistant's HTTP auth middleware."""
    try:
        from homeassistant.components.http import HomeAssistantView as _BaseView
    except Exception:
        class _BaseView:  # type: ignore[no-redef]
            pass

    class JarvisIntrusionSnapshotView(_BaseView):
        url = f"{SNAPSHOT_URL_BASE}/{{filename}}"
        name = "api:jarvis:intrusion_snapshot"
        requires_auth = True

        async def get(self, request, filename: str):
            from aiohttp import web
            hass = request.app.get("hass")
            if hass is not None:
                raw = await hass.async_add_executor_job(_read_snapshot_bytes, filename, hass)
            else:
                raw = _read_snapshot_bytes(filename)
            if not raw:
                return web.Response(status=404)
            return web.Response(
                body=raw,
                content_type="image/jpeg",
                headers={"Cache-Control": "private, max-age=300"},
            )

    return JarvisIntrusionSnapshotView


def register_snapshot_view(hass) -> bool:
    """Register the authenticated intrusion snapshot HTTP view on ``hass.http``
    (idempotent, best-effort, never raises)."""
    try:
        http = getattr(hass, "http", None)
        if http is None or not hasattr(http, "register_view"):
            return False
        view_cls = build_snapshot_view_class()
        http.register_view(view_cls())
        return True
    except Exception as exc:
        _LOGGER.debug("intrusion snapshot view register note: %s", exc)
        return False


async def capture_snapshot(hass, camera_entity: str,
                           tag: str = "intrusion") -> Optional[dict]:
    """Grab a still from camera_entity and write it to the private snapshot dir.
    Returns {path, url, filename, camera, ts} or None. Never raises."""
    if not camera_entity:
        return None
    try:
        global SNAPSHOT_DIR
        if has_hass_config_path(hass):
            SNAPSHOT_DIR = config_path_str("jarvis", "intrusion_snaps", hass=hass)
        from homeassistant.components.camera import async_get_image as _get_image
        image = await _get_image(hass, camera_entity, timeout=10)
        content = getattr(image, "content", None)
        if not content:
            return None
        ts = int(time.time())
        safe_tag = re.sub(r"[^a-zA-Z0-9_-]", "_", str(tag or "intrusion"))[:32] or "intrusion"
        safe_slug = re.sub(r"[^a-zA-Z0-9_-]", "_", camera_entity.split(".", 1)[-1])[:64] or "cam"
        fname = f"{safe_tag}_{safe_slug}_{ts}.jpg"
        path = os.path.join(_snapshot_dir(hass=hass), fname)
        await hass.async_add_executor_job(_store_snapshot, path, content)
        info = {
            "path": path,
            "url": f"{SNAPSHOT_URL_BASE}/{fname}",
            "filename": fname,
            "camera": camera_entity,
            "ts": ts,
        }
        global _last_snapshot
        _last_snapshot = info
        _LOGGER.info("JARVIS: intrusion snapshot saved from %s → %s",
                     camera_entity, info["url"])
        return info
    except Exception as exc:
        _LOGGER.debug("intrusion snapshot failed for %s: %s", camera_entity, exc)
        return None


def _write_bytes(path: str, data: bytes) -> None:
    from . import paths as _paths
    _paths.atomic_write_bytes(path, data)


def _store_snapshot(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _write_bytes(path, data)
    _prune_old()


def _prune_old() -> None:
    try:
        snap_dir = _snapshot_dir()
        files = [
            os.path.join(snap_dir, f)
            for f in os.listdir(snap_dir)
            if f.endswith(".jpg") and not os.path.islink(os.path.join(snap_dir, f))
        ]
        files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        for old in files[_MAX_SNAPSHOTS:]:
            try:
                os.remove(old)
            except Exception:
                pass
    except Exception:
        pass


def last_snapshot() -> Optional[dict]:
    """The most recent intrusion snapshot info, or None."""
    return _last_snapshot or None


# ── false-alarm call-off ─────────────────────────────────────────────────────

def set_last_decision_id(record_id, *, generation: Optional[int] = None) -> Optional[int]:
    """Remember the decision_record row id of the most recent intrusion, so a
    later call-off attaches its outcome to *that* record rather than guessing
    the most-recent-of-kind (which mis-attributes when intrusions overlap).

    A stale task can resume after a dismissal. When that generation was dismissed
    while its insert was pending, return its record ID so the caller can persist
    the outcome against the exact row instead of publishing it as active.
    """
    global _last_decision_id
    if record_id is None:
        if generation is not None:
            _pending_decision_generations.discard(generation)
            _dismissed_decision_generations.discard(generation)
        return None
    try:
        decision_id = int(record_id)
    except Exception:
        if generation is not None:
            _pending_decision_generations.discard(generation)
            _dismissed_decision_generations.discard(generation)
        return None
    if generation is not None:
        _pending_decision_generations.discard(generation)
        if generation in _dismissed_decision_generations:
            _dismissed_decision_generations.discard(generation)
            return decision_id
        if generation != _decision_generation:
            return None
    _last_decision_id = decision_id
    return None


def _dismiss_intrusion_state(reason: str = "") -> tuple[dict, int | None, bool]:
    """Declare the current/last intrusion a false alarm. Sets a suppression
    window so the SafetyManager stops escalating, and records it. The
    SafetyManager consults is_called_off() and clears its investigation. Never
    raises."""
    global _called_off_until, _last_decision_id, _decision_generation
    dismissed_generation = _decision_generation
    decision_pending = dismissed_generation in _pending_decision_generations
    if decision_pending:
        _dismissed_decision_generations.add(dismissed_generation)
    _decision_generation += 1
    _called_off_until = time.time() + _CALLOFF_COOLDOWN
    rec = {
        "ts": int(time.time()),
        "reason": str(reason or ""),
        "camera": (_last_snapshot or {}).get("camera", ""),
    }
    _false_alarms.append(rec)
    if len(_false_alarms) > 50:
        del _false_alarms[:-50]
    # Feed the learning: a dismissal labels this episode a false alarm, so
    # repeatedly calling off the same nuisance opening teaches the damping.
    learned_id = _autolabel_calloff_false()
    _LOGGER.info("JARVIS: intrusion called off by user%s — suppressing escalation "
                 "for %ds%s", f" ({reason})" if reason else "",
                 int(_CALLOFF_COOLDOWN),
                 f"; learned false for {learned_id}" if learned_id else "")
    decision_id = _last_decision_id
    _last_decision_id = None
    return ({"ok": True, "suppressed_seconds": int(_CALLOFF_COOLDOWN),
             "recorded": rec, "learned_false_event": learned_id},
            decision_id, decision_pending)


def _persist_dismissal(decision_id: int | None) -> None:
    try:  # Decision Record outcome: a called-off intrusion was a false alarm.
        from . import decision_record
        if decision_id is not None:
            # Attach the verdict to the exact record for this intrusion.
            if not decision_record.set_outcome(
                    decision_id, "wrong", "dismiss_intrusion"):
                # Already judged or gone — fall back to most-recent-of-kind.
                decision_record.set_outcome_recent(
                    "intrusion", "wrong", "dismiss_intrusion", max_age=7200.0)
        else:
            decision_record.set_outcome_recent(
                "intrusion", "wrong", "dismiss_intrusion", max_age=7200.0)
    except Exception:
        pass


def dismiss_intrusion(reason: str = "") -> dict:
    result, decision_id, decision_pending = _dismiss_intrusion_state(reason)
    if result.get("learned_false_event"):
        _save_log()
    if not decision_pending:
        _persist_dismissal(decision_id)
    return result


async def async_dismiss_intrusion(hass, reason: str = "") -> dict:
    # Load the event log off the loop so the auto-'false' label below does not
    # touch disk on the event loop.
    try:
        await async_load(hass)
    except Exception:
        pass
    result, decision_id, decision_pending = _dismiss_intrusion_state(reason)
    if result.get("learned_false_event"):
        # Persist the auto-'false' label off the event loop.
        try:
            await _async_persist(hass)
        except Exception:
            pass
    if decision_pending:
        return result
    persist_task = hass.async_add_executor_job(
        _persist_dismissal, decision_id
    )
    try:
        await asyncio.shield(persist_task)
    except asyncio.CancelledError:
        await asyncio.shield(persist_task)
        raise
    # Shadow: resolve the mirrored situation as a false alarm — AFTER the shielded
    # persist so it never changes the critical path's cancellation semantics.
    try:
        await hass.async_add_executor_job(functools.partial(
            _mirror_situation_sync, hass, "dismissed", reason=reason))
    except Exception:
        pass
    return result


def is_called_off() -> bool:
    """Whether a user call-off is currently suppressing escalation."""
    return time.time() < _called_off_until


def clear_calloff() -> None:
    """Reset the suppression (e.g. on a genuinely new, unrelated trigger)."""
    global _called_off_until, _acknowledged_ts
    _called_off_until = 0.0
    _acknowledged_ts = 0.0


def false_alarm_count(within_seconds: float = 86400.0) -> int:
    """How many false alarms the user has called off recently (for learning /
    threshold tuning). Default window: 24h."""
    cutoff = time.time() - within_seconds
    return sum(1 for r in _false_alarms if r.get("ts", 0) >= cutoff)


def status() -> dict:
    """Snapshot + call-off status for the panel/agent."""
    return {
        "last_snapshot": _last_snapshot or None,
        "called_off": is_called_off(),
        "acknowledged": is_acknowledged(),
        "suppressed_for": max(0, int(_called_off_until - time.time())),
        "false_alarms_24h": false_alarm_count(),
    }


# ── event log + labeling + learning (v6.76.0) ────────────────────────────────
# A reviewable history of every intrusion event with its snapshot, which the
# user can label real/false. Those labels feed a narrow suppression: a pattern
# repeatedly labelled a false alarm stops firing the LOW-CONFIDENCE alerts (the
# initial "investigating" ping and the unanswered "unresolved" notice).
#
# HARD SAFETY RULE: learning may NEVER suppress a CONFIRMED intrusion — a person
# confirmed on camera by vision, or motion tracing a real inward route, always
# alerts regardless of how many times a pattern was called a false alarm. The
# learning only damps the noisy, unconfirmed path.

LOG_PATH = config_path("jarvis", "intrusion_log.json")
_MAX_LOG = 200                 # keep the last N events
_LEARN_WINDOW = 30 * 86400.0   # labels older than this stop counting
_LEARN_MIN_FALSE = 3           # this many false labels ⇒ damp the weak alerts
_log: list = []
_log_loaded = False


def _load_log() -> list:
    """Read the persisted event log (once per run). Never raises."""
    global _log, _log_loaded
    if _log_loaded:
        return _log
    _log_loaded = True
    try:
        if LOG_PATH.exists():
            with open(LOG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                _log = data[-_MAX_LOG:]
                for ev in _log:
                    if not isinstance(ev, dict):
                        continue
                    url = ev.get("snapshot_url") or ""
                    fname = ev.get("snapshot_filename") or ""
                    if not fname and url:
                        cand = os.path.basename(url.split("?", 1)[0])
                        if _SAFE_SNAPSHOT_RE.match(cand):
                            fname = cand
                    if fname:
                        ev["snapshot_filename"] = fname
                        if url.startswith("/local/jarvis/intrusion/"):
                            ev["snapshot_url"] = f"{SNAPSHOT_URL_BASE}/{fname}"
    except Exception as exc:
        _LOGGER.debug("intrusion log: load failed: %s", exc)
        _log = []
    return _log


def _write_log(data: list) -> None:
    """Blocking write of an event-log snapshot. Never raises."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, default=str)
    except Exception as exc:
        _LOGGER.debug("intrusion log: save failed: %s", exc)


def _save_log() -> None:
    """Persist the event log (blocking). Never raises."""
    _write_log(list(_log[-_MAX_LOG:]))


async def async_load(hass) -> None:
    """Do the one-time log read off the event loop, so later sync reads
    (get_log, learning_summary, should_damp_weak_alert) never touch disk."""
    if not _log_loaded:
        await hass.async_add_executor_job(_load_log)


async def _async_persist(hass) -> None:
    # Snapshot on the loop (where the log is mutated); write in the executor.
    await hass.async_add_executor_job(_write_log, list(_log[-_MAX_LOG:]))


def _pattern_key(area: Optional[str], camera: Optional[str],
                 ts: Optional[float] = None) -> str:
    """Group events by where + roughly when, so 'the kitchen window in the
    afternoon' is one learnable pattern."""
    where = (area or camera or "unknown").strip().lower()
    hour = time.localtime(ts or time.time()).tm_hour
    bucket = hour // 3           # 8 three-hour buckets across the day
    return f"{where}|{bucket}"


def record_event(kind: str, reason: str = "", breach: Optional[str] = None,
                 breach_area: Optional[str] = None, camera: Optional[str] = None,
                 snapshot: Optional[dict] = None, zones: Optional[list] = None,
                 max_depth: Optional[int] = None, save: bool = True) -> dict:
    """Append an intrusion event to the reviewable log. kind is one of
    'investigating' | 'unresolved' | 'confirmed' | 'false_alarm'. Never raises.
    Event-loop callers use :func:`async_record_event`."""
    _load_log()
    ts = time.time()
    snap = snapshot or {}
    snap_url = snap.get("url") or ""
    snap_fname = snap.get("filename") or (
        os.path.basename(snap_url.split("?", 1)[0]) if snap_url else ""
    )
    ev = {
        "id": f"evt_{int(ts)}_{len(_log)}",
        "ts": ts,
        "kind": str(kind or "investigating"),
        "reason": reason or "",
        "breach": breach or "",
        "breach_area": breach_area or "",
        "camera": camera or snap.get("camera") or "",
        "snapshot_url": snap_url,
        "snapshot_filename": snap_fname,
        "snapshot_path": snap.get("path") or "",
        "zones": list(zones or []),
        "max_depth": max_depth,
        "label": None,
        "pattern": _pattern_key(breach_area, camera, ts),
    }
    _log.append(ev)
    if len(_log) > _MAX_LOG:
        del _log[:-_MAX_LOG]
    if save:
        _save_log()
    return ev


async def async_record_event(hass, kind: str, **kwargs) -> dict:
    """:func:`record_event` for event-loop callers (file I/O in the executor)."""
    await async_load(hass)
    ev = record_event(kind, save=False, **kwargs)
    await _async_persist(hass)
    # Shadow: mirror the lifecycle into kernel.situation, off-loop, best-effort.
    try:
        await hass.async_add_executor_job(functools.partial(
            _mirror_situation_sync, hass, kind,
            reason=kwargs.get("reason", "") or "",
            breach_area=kwargs.get("breach_area"),
            camera=kwargs.get("camera")))
    except Exception:
        pass
    return ev


def get_log(limit: int = 50) -> list:
    """Most recent events first, for the panel."""
    _load_log()
    try:
        limit = max(1, min(int(limit), _MAX_LOG))
    except (ValueError, TypeError):
        limit = 50
    return list(reversed(_log[-limit:]))


def label_event(event_id: str, label: str, save: bool = True) -> dict:
    """Mark an event 'real' or 'false' (or None to clear). This is the training
    signal. Never raises."""
    _load_log()
    if label not in ("real", "false", None, ""):
        return {"ok": False, "error": "label must be 'real' or 'false'"}
    label = label or None
    for ev in _log:
        if ev.get("id") == event_id:
            ev["label"] = label
            ev["labeled_ts"] = time.time()
            if save:
                _save_log()
            return {"ok": True, "id": event_id, "label": label}
    return {"ok": False, "error": "event not found"}


async def async_label_event(hass, event_id: str, label: str) -> dict:
    """:func:`label_event` for event-loop callers (file I/O in the executor)."""
    await async_load(hass)
    res = label_event(event_id, label, save=False)
    if res.get("ok"):
        await _async_persist(hass)
    return res


def _autolabel_calloff_false(max_age: float = 7200.0) -> Optional[str]:
    """When the user calls off an intrusion as a false alarm, label the current
    episode's most recent event 'false' IN THE LOG, so a dismissal actually
    teaches the pattern — not just the 10-minute suppression window.

    This closes the gap Sam hit ('I declared it a false alarm many times and it
    never sank in'): the weak-alert damping needs ``_LEARN_MIN_FALSE`` false
    *labels* for a place/time pattern, and before this a call-off produced none.
    Now each dismissal contributes one, so repeatedly calling off the same
    nuisance opening eventually quiets its initial ping.

    SAFETY: never overrides a 'real' label, and because
    :func:`should_damp_weak_alert` is consulted ONLY for the low-confidence
    pings (never the confirmed path), an auto-'false' can never silence a
    genuine, confirmed intrusion. Mutates ``_log`` in memory only; the caller
    persists. Returns the labelled event id, or None. Never raises."""
    try:
        _load_log()
        cutoff = time.time() - max_age
        recent = [e for e in _log if e.get("ts", 0) >= cutoff]
        if not recent:
            return None
        ev = recent[-1]            # the event of the episode being dismissed
        if ev.get("label") == "real":
            # Confirmed-real in-window: do not learn to ignore this place/time.
            return None
        if ev.get("label") == "false":
            return ev.get("id")    # already counted toward the pattern
        ev["label"] = "false"
        ev["labeled_ts"] = time.time()
        ev["label_source"] = "calloff"
        return ev.get("id")
    except Exception:
        return None


def pattern_verdict(area: Optional[str], camera: Optional[str],
                    ts: Optional[float] = None) -> dict:
    """How this location/time pattern has been labelled historically.
    {false_count, real_count, damp} — damp=True means the weak alerts for this
    pattern should stay quiet. A single 'real' label anywhere in the window
    cancels damping outright: if it was ever genuinely an intruder here, we do
    not learn to ignore it."""
    _load_log()
    key = _pattern_key(area, camera, ts)
    cutoff = time.time() - _LEARN_WINDOW
    false_n = real_n = 0
    for ev in _log:
        if ev.get("pattern") != key or ev.get("ts", 0) < cutoff:
            continue
        if ev.get("label") == "false":
            false_n += 1
        elif ev.get("label") == "real":
            real_n += 1
    damp = (real_n == 0) and (false_n >= _LEARN_MIN_FALSE)
    return {"false_count": false_n, "real_count": real_n, "damp": damp,
            "pattern": key}


def should_damp_weak_alert(area: Optional[str], camera: Optional[str]) -> bool:
    """True when the low-confidence alerts for this pattern should stay quiet.
    NEVER consulted for a confirmed intrusion — only for the initial
    'investigating' ping and the unanswered 'unresolved' notice."""
    try:
        return bool(pattern_verdict(area, camera).get("damp"))
    except Exception:
        return False


def learning_summary() -> dict:
    """Panel summary of what JARVIS has learned from labels."""
    _load_log()
    labeled = [e for e in _log if e.get("label")]
    patterns: dict = {}
    for e in labeled:
        p = e.get("pattern") or "?"
        d = patterns.setdefault(p, {"false": 0, "real": 0})
        d[e["label"]] = d.get(e["label"], 0) + 1
    damped = [p for p, d in patterns.items()
              if d.get("real", 0) == 0 and d.get("false", 0) >= _LEARN_MIN_FALSE]
    return {
        "events": len(_log),
        "labeled": len(labeled),
        "patterns": patterns,
        "damped_patterns": damped,
        "min_false_to_damp": _LEARN_MIN_FALSE,
    }
