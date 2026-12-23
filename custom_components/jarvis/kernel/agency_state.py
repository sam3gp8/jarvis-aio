"""Continuity of self — durable agency state + restart recovery (roadmap Phase I).

The execution journal (``kernel.journal``, H4) already recovers in-flight *plan
steps* after a restart. But JARVIS's sense of what it is *in the middle of* — the
goals it is pursuing, the situations it has open, the operating mode it is in —
lives only in memory and is lost on every reboot. This module is the durable
record of that **agency state**: a small, versioned snapshot of JARVIS's ongoing
commitments, written through the one persistence seam, so that after a restart
JARVIS can know (and later resume) what it was doing rather than waking up blank.

Phase I lands this primitive **pure**: it captures, stores and reloads the
snapshot, renders a human/log *continuity summary*, and reconciles a reloaded
snapshot against what is still live — but nothing live is wired to it yet
(bootstrap capture is I2/shadow; boot-time reconcile is I3/parity; resuming or
announcing continuity is I4/enforce). No Home Assistant import — callers pass
plain extracted data — so it is deterministic and unit-testable on a real temp DB.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from . import persistence

_LOGGER = logging.getLogger(__name__)

# Bump when the persisted payload shape changes incompatibly. A snapshot written
# by a newer schema is ignored on load (fail-safe to "no prior state") rather than
# mis-parsed — continuity is best-effort and must never raise into the boot path.
# v1 → v2 migration is handled transparently in AgencyState.from_json().
SCHEMA_VERSION = 2

# Commitment kinds JARVIS currently tracks. Open-ended on purpose: unknown kinds
# round-trip untouched so a newer capture site can add one without a migration.
GOAL = "goal"
SITUATION = "situation"

# Recovery classifications (#M5).
RESUME_SAFE = "safe_to_resume"
RESUME_CONFIRM = "confirm"
RESUME_REPLAN = "replan"
RESUME_ABANDON = "abandon"

_TABLE = "agency_snapshots"
_DECISIONS_TABLE = "resume_decisions"

_MIGRATIONS = [
    lambda conn: conn.execute(
        f"CREATE TABLE IF NOT EXISTS {_TABLE} ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " captured_ts REAL NOT NULL,"
        " schema_version INTEGER NOT NULL,"
        " payload TEXT NOT NULL)"
    ),
    lambda conn: conn.execute(
        f"CREATE INDEX IF NOT EXISTS idx_{_TABLE}_captured ON {_TABLE} (captured_ts)"
    ),
    lambda conn: conn.execute(
        f"CREATE TABLE IF NOT EXISTS {_DECISIONS_TABLE} ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " ts REAL NOT NULL,"
        " classification TEXT NOT NULL,"
        " payload TEXT NOT NULL)"
    ),
]


@dataclass(frozen=True)
class Commitment:
    """One thing JARVIS is in the middle of — a pursued goal, an open situation."""

    kind: str
    id: str
    label: str = ""
    status: str = ""
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.id,
            "label": self.label,
            "status": self.status,
            "detail": self.detail,
        }

    @classmethod
    def from_dict(cls, d: Mapping) -> "Commitment":
        return cls(
            kind=str(d.get("kind", "")),
            id=str(d.get("id", "")),
            label=str(d.get("label", "")),
            status=str(d.get("status", "")),
            detail=str(d.get("detail", "")),
        )


@dataclass(frozen=True)
class CognitiveContext:
    """The *cognitive* half of continuity (Phase I-B): what JARVIS was thinking,
    not just what it committed to. Every field is optional and defaults empty, so
    a commitment-only snapshot (I-A) round-trips unchanged and a capture site adds
    only the subsystems that exist yet. Scalars are short summary strings; the
    tuple fields are lists of short summary strings. Pure — callers pass already
    extracted summaries, so no HA import and nothing here raises."""

    identity: str = ""                       # who JARVIS believes it is serving
    intent: str = ""                         # the current intent
    plan: str = ""                           # chosen-plan summary
    authority: str = ""                      # authority context summary
    autonomy: str = ""                       # autonomy state summary
    execution: str = ""                      # execution state summary
    learning: str = ""                       # learning state summary
    beliefs: Tuple[str, ...] = ()            # salient belief summaries
    attention: Tuple[str, ...] = ()          # attention / working-memory focus
    delegations: Tuple[str, ...] = ()        # open delegations
    pending_verifications: Tuple[str, ...] = ()
    uncertainty: Tuple[str, ...] = ()        # unresolved uncertainty
    causality: Tuple[str, ...] = ()          # recent causal links

    _SCALARS = ("identity", "intent", "plan", "authority", "autonomy",
                "execution", "learning")
    _LISTS = ("beliefs", "attention", "delegations", "pending_verifications",
              "uncertainty", "causality")

    def is_empty(self) -> bool:
        return not (
            any(getattr(self, s) for s in self._SCALARS)
            or any(getattr(self, l) for l in self._LISTS)
        )

    def to_dict(self) -> dict:
        d = {s: getattr(self, s) for s in self._SCALARS if getattr(self, s)}
        for l in self._LISTS:
            v = getattr(self, l)
            if v:
                d[l] = list(v)
        return d

    @classmethod
    def from_dict(cls, d: Mapping) -> "CognitiveContext":
        kw = {s: str(d.get(s, "") or "") for s in cls._SCALARS}
        for l in cls._LISTS:
            kw[l] = tuple(str(x) for x in (d.get(l) or ()))
        return cls(**kw)


@dataclass(frozen=True)
class AgencyState:
    """A point-in-time snapshot of JARVIS's ongoing agency."""

    captured_ts: float
    mode: Optional[str] = None
    commitments: Tuple[Commitment, ...] = ()
    cognitive: Optional[CognitiveContext] = None
    schema_version: int = SCHEMA_VERSION
    meta: Optional[Mapping[str, Any]] = None

    def of_kind(self, kind: str) -> List[Commitment]:
        return [c for c in self.commitments if c.kind == kind]

    @property
    def goals(self) -> List[Commitment]:
        return self.of_kind(GOAL)

    @property
    def situations(self) -> List[Commitment]:
        return self.of_kind(SITUATION)

    def to_json(self) -> str:
        payload: Dict[str, Any] = {
            "schema_version": self.schema_version,
            "captured_ts": self.captured_ts,
            "mode": self.mode,
            "commitments": [c.to_dict() for c in self.commitments],
        }
        # Additive + backward-compatible: only present when there is cognitive
        # content, so a commitment-only snapshot serializes byte-identically to I-A.
        if self.cognitive is not None and not self.cognitive.is_empty():
            payload["cognitive"] = self.cognitive.to_dict()
        if self.meta:
            payload["meta"] = dict(self.meta)
        return json.dumps(payload, separators=(",", ":"), sort_keys=True)

    @classmethod
    def from_json(cls, raw: str) -> "AgencyState":
        d = json.loads(raw)
        if not isinstance(d, Mapping):
            raise ValueError("agency snapshot payload must be a JSON object")
        sv = int(d.get("schema_version", SCHEMA_VERSION))
        if sv > SCHEMA_VERSION:
            raise ValueError(f"unsupported agency snapshot schema_version={sv}")
        comms = tuple(
            Commitment.from_dict(c) for c in (d.get("commitments") or [])
            if isinstance(c, Mapping)
        )
        cog_raw = d.get("cognitive")
        cognitive = (CognitiveContext.from_dict(cog_raw)
                     if isinstance(cog_raw, Mapping) else None)
        meta_raw = d.get("meta")
        meta = dict(meta_raw) if isinstance(meta_raw, Mapping) and meta_raw else None
        # v1 → v2 migration preserves schema_version=sv while accepting optional meta.
        return cls(
            captured_ts=float(d.get("captured_ts", 0.0)),
            mode=d.get("mode"),
            commitments=comms,
            cognitive=cognitive,
            schema_version=sv,
            meta=meta,
        )


def _commitments_from(kind: str, rows: Iterable[Mapping]) -> List[Commitment]:
    out: List[Commitment] = []
    for r in rows or ():
        if not isinstance(r, Mapping):
            continue
        cid = r.get("id")
        if cid is None or str(cid) == "":
            continue  # a commitment with no stable id can't be reconciled; skip
        out.append(
            Commitment(
                kind=kind,
                id=str(cid),
                label=str(r.get("label", "") or ""),
                status=str(r.get("status", "") or ""),
                detail=str(r.get("detail", "") or ""),
            )
        )
    return out


def capture(
    *,
    mode: Optional[str] = None,
    goals: Iterable[Mapping] = (),
    situations: Iterable[Mapping] = (),
    extra: Iterable[Commitment] = (),
    cognitive: Optional[CognitiveContext] = None,
    meta: Optional[Mapping[str, Any]] = None,
    now: Optional[Callable[[], float]] = None,
) -> AgencyState:
    """Build an :class:`AgencyState` from plain, already-extracted data.

    ``goals`` / ``situations`` are iterables of mappings with an ``id`` (required;
    rows without one are skipped) and optional ``label`` / ``status`` / ``detail``.
    ``extra`` lets a caller add commitments of other kinds directly. ``cognitive``
    optionally attaches the Phase I-B cognitive context (identity / intent / plan /
    beliefs / …); an empty or omitted one is dropped so the snapshot stays
    commitment-only. Pure: the caller does the HA-side extraction, so this stays
    unit-testable and never raises into a capture path.
    """
    clock = now or time.time
    commitments: List[Commitment] = []
    commitments.extend(_commitments_from(GOAL, goals))
    commitments.extend(_commitments_from(SITUATION, situations))
    commitments.extend(c for c in extra if isinstance(c, Commitment))
    cog = cognitive if (cognitive is not None and not cognitive.is_empty()) else None
    meta_dict = dict(meta) if isinstance(meta, Mapping) and meta else None
    return AgencyState(
        captured_ts=float(clock()),
        mode=(str(mode) if mode is not None else None),
        commitments=tuple(commitments),
        cognitive=cog,
        meta=meta_dict,
    )


def continuity_summary(
    state: Optional[AgencyState],
    *,
    now: Optional[Callable[[], float]] = None,
    include_cognitive: bool = True,
) -> str:
    """A one-line, log/announce-friendly description of a reloaded snapshot.

    ``include_cognitive`` controls whether the Phase I-B cognitive headline
    (intent / chosen plan) is surfaced. Default True keeps the full summary; a
    caller resuming under the I-A fail-safe (commitment-only continuity) passes
    False to omit it — used by the I-B.4 resume gate.
    """
    if state is None:
        return "continuity: no prior agency snapshot"
    clock = now or time.time
    parts: List[str] = []
    if state.mode:
        parts.append(f"mode={state.mode}")
    ng, ns = len(state.goals), len(state.situations)
    if ng:
        parts.append(f"{ng} goal{'s' if ng != 1 else ''}")
    if ns:
        parts.append(f"{ns} open situation{'s' if ns != 1 else ''}")
    cog = state.cognitive
    if include_cognitive and cog is not None and not cog.is_empty():
        # Surface the headline cognitive facts (I-B) when present — intent and
        # chosen plan are what "resume what I was thinking" most needs.
        if cog.intent:
            parts.append(f"intent={cog.intent}")
        if cog.plan:
            parts.append(f"plan={cog.plan}")
    if not parts:
        parts.append("nothing in flight")
    age = max(0, int(clock() - state.captured_ts))
    return f"continuity: {' · '.join(parts)} (captured {age}s ago)"


def spoken_resume_summary(
    state: Optional[AgencyState],
    *,
    include_cognitive: bool = True,
) -> str:
    """A natural-language, TTS-friendly rendering of a reloaded snapshot — the
    line JARVIS *says aloud* on a boot resume, as opposed to the ``key=value``
    :func:`continuity_summary` that belongs in a log.

    Leads with what it was mid-thought on (intent / chosen plan) when
    ``include_cognitive`` is set and present, then what it is still tracking
    (goals / open situations). Returns ``''`` when there is nothing worth saying,
    so the announce stays silent rather than speaking an empty or technical line.
    Pure; never raises.
    """
    if state is None:
        return ""
    sentences: List[str] = []
    cog = state.cognitive
    if include_cognitive and cog is not None and not cog.is_empty():
        if cog.intent:
            sentences.append(f"Before the restart, I was working on {cog.intent}.")
        if cog.plan:
            sentences.append(f"My next step was {cog.plan}.")
    ng, ns = len(state.goals), len(state.situations)
    tracking: List[str] = []
    if ng:
        tracking.append(f"{ng} goal{'s' if ng != 1 else ''}")
    if ns:
        tracking.append(f"{ns} open situation{'s' if ns != 1 else ''}")
    if tracking:
        sentences.append("I'm still tracking " + " and ".join(tracking) + ".")
    if not sentences:
        return ""
    return "I'm back online. " + " ".join(sentences)


@dataclass(frozen=True)
class ReconcileReport:
    """Which reloaded commitments are still live, and which vanished while down."""

    still_live: Tuple[Commitment, ...] = ()
    vanished: Tuple[Commitment, ...] = ()

    @property
    def resumable(self) -> bool:
        return bool(self.still_live)

    def to_dict(self) -> dict:
        return {
            "still_live": [c.to_dict() for c in self.still_live],
            "vanished": [c.to_dict() for c in self.vanished],
            "live_count": len(self.still_live),
            "vanished_count": len(self.vanished),
        }


def reconcile(
    state: Optional[AgencyState],
    *,
    live_goal_ids: Iterable[str] = (),
    live_situation_ids: Iterable[str] = (),
) -> ReconcileReport:
    """Split a reloaded snapshot's commitments into those still live vs gone.

    A reloaded goal/situation is "still live" only if its id is in the matching
    live-id set the caller passes (goals checked against ``live_goal_ids``,
    situations against ``live_situation_ids``). Commitments of any other kind are
    treated as still live (nothing here can disprove them). Pure and total.
    """
    if state is None:
        return ReconcileReport()
    g_live = {str(x) for x in live_goal_ids}
    s_live = {str(x) for x in live_situation_ids}
    live: List[Commitment] = []
    gone: List[Commitment] = []
    for c in state.commitments:
        if c.kind == GOAL:
            (live if c.id in g_live else gone).append(c)
        elif c.kind == SITUATION:
            (live if c.id in s_live else gone).append(c)
        else:
            live.append(c)
    return ReconcileReport(still_live=tuple(live), vanished=tuple(gone))


@dataclass(frozen=True)
class CognitiveReconcileReport:
    """How a reloaded cognitive snapshot compares to live cognitive state (I-B
    parity). ``agreed`` are fields whose value persisted across the restart;
    ``changed`` are fields whose value differs now. Only fields populated on
    either side are judged."""

    agreed: Tuple[str, ...] = ()
    changed: Tuple[str, ...] = ()

    @property
    def consistent(self) -> bool:
        """True when nothing a reload remembered has changed since the restart."""
        return not self.changed

    def to_dict(self) -> dict:
        return {
            "agreed": list(self.agreed),
            "changed": list(self.changed),
            "agreed_count": len(self.agreed),
            "changed_count": len(self.changed),
        }


def reconcile_cognitive(
    prev: Optional[CognitiveContext],
    live: Optional[CognitiveContext],
) -> CognitiveReconcileReport:
    """Field-by-field agreement between a reloaded cognitive context and the live
    one (I-B — parity).

    Only fields populated on *either* side are judged (a field empty on both is
    not interesting). A field "agrees" when the two carry the same value — scalars
    compared directly, list fields as ordered tuples — otherwise it "changed".
    Either side may be ``None`` (treated as all-empty). Pure and total; drives
    nothing — the caller only logs the result.
    """
    scalars = CognitiveContext._SCALARS
    lists = CognitiveContext._LISTS
    agreed: List[str] = []
    changed: List[str] = []
    for f in scalars:
        pv = str(getattr(prev, f, "") or "") if prev is not None else ""
        lv = str(getattr(live, f, "") or "") if live is not None else ""
        if not (pv or lv):
            continue
        (agreed if pv == lv else changed).append(f)
    for f in lists:
        pv = tuple(getattr(prev, f, ()) or ()) if prev is not None else ()
        lv = tuple(getattr(live, f, ()) or ()) if live is not None else ()
        if not (pv or lv):
            continue
        (agreed if pv == lv else changed).append(f)
    return CognitiveReconcileReport(agreed=tuple(agreed), changed=tuple(changed))


class AgencyStore:
    """Durable, append-only store of agency snapshots (newest wins on load).

    Backed by its own DB file through ``kernel.persistence`` (no schema merge).
    Keeps only the newest ``keep`` snapshots so the table can't grow unbounded.
    """

    def __init__(
        self,
        db_path,
        *,
        keep: int = 20,
        now: Optional[Callable[[], float]] = None,
    ) -> None:
        self._db_path = str(db_path)
        self._keep = max(1, int(keep))
        self._now = now or time.time
        persistence.run_migrations(self._db_path, _MIGRATIONS)

    def save(self, state: AgencyState) -> int:
        """Append ``state`` and prune to the newest ``keep``. Returns its row id."""
        with persistence.transaction(self._db_path) as conn:
            cur = conn.execute(
                f"INSERT INTO {_TABLE} (captured_ts, schema_version, payload) "
                "VALUES (?,?,?)",
                (float(state.captured_ts), int(state.schema_version), state.to_json()),
            )
            row_id = int(cur.lastrowid)
            conn.execute(
                f"DELETE FROM {_TABLE} WHERE id NOT IN "
                f"(SELECT id FROM {_TABLE} ORDER BY id DESC LIMIT ?)",
                (self._keep,),
            )
        return row_id

    def load_latest(self) -> Optional[AgencyState]:
        """The most recent snapshot this schema can read, or None.

        A snapshot stamped with a newer ``schema_version`` than we understand is
        skipped (not mis-parsed), falling back to the newest readable one — or
        None. Never raises; a corrupt payload is logged and skipped.
        """
        conn = persistence.connect(self._db_path)
        try:
            rows = conn.execute(
                f"SELECT schema_version, payload FROM {_TABLE} ORDER BY id DESC"
            ).fetchall()
        finally:
            conn.close()
        for schema_version, payload in rows:
            if int(schema_version) > SCHEMA_VERSION:
                continue
            try:
                return AgencyState.from_json(payload)
            except Exception as exc:  # pragma: no cover - defensive
                _LOGGER.debug("agency_state: skipping unreadable snapshot: %s", exc)
                continue
        return None

    def count(self) -> int:
        conn = persistence.connect(self._db_path)
        try:
            return int(conn.execute(f"SELECT COUNT(*) FROM {_TABLE}").fetchone()[0])
        finally:
            conn.close()

    def clear(self) -> None:
        with persistence.transaction(self._db_path) as conn:
            conn.execute(f"DELETE FROM {_TABLE}")

    def record_resume_decision(self, decision: "ResumeDecision") -> int:
        """Durably journal a boot resume decision for audit & explanation (#M5)."""
        with persistence.transaction(self._db_path) as conn:
            cur = conn.execute(
                f"INSERT INTO {_DECISIONS_TABLE} (ts, classification, payload) "
                "VALUES (?,?,?)",
                (
                    float(decision.ts),
                    str(decision.classification),
                    json.dumps(decision.to_dict(), separators=(",", ":"), sort_keys=True),
                ),
            )
            row_id = int(cur.lastrowid)
            conn.execute(
                f"DELETE FROM {_DECISIONS_TABLE} WHERE id NOT IN "
                f"(SELECT id FROM {_DECISIONS_TABLE} ORDER BY id DESC LIMIT ?)",
                (max(20, self._keep),),
            )
        return row_id

    def recent_resume_decisions(self, limit: int = 20) -> List[Dict[str, Any]]:
        conn = persistence.connect(self._db_path)
        try:
            rows = conn.execute(
                f"SELECT payload FROM {_DECISIONS_TABLE} ORDER BY id DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        finally:
            conn.close()
        out: List[Dict[str, Any]] = []
        for (raw,) in rows:
            try:
                out.append(json.loads(raw))
            except Exception:
                continue
        return out


@dataclass(frozen=True)
class ResumeDecision:
    """Explainable recovery classification produced at restart (#M5)."""

    classification: str
    reasons: Tuple[str, ...] = ()
    confidence: float = 1.0
    uncertainty: Tuple[str, ...] = ()
    stale_identity_stripped: bool = False
    stale_authority_stripped: bool = False
    delegation_issues: Tuple[str, ...] = ()
    changed_ha_entities: Tuple[str, ...] = ()
    plan_breakdown: Optional[Dict[str, Any]] = None
    long_horizon_reports: Tuple[Dict[str, Any], ...] = ()
    explanation: str = ""
    ts: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "classification": self.classification,
            "reasons": list(self.reasons),
            "confidence": round(max(0.0, min(1.0, float(self.confidence))), 4),
            "uncertainty": list(self.uncertainty),
            "stale_identity_stripped": self.stale_identity_stripped,
            "stale_authority_stripped": self.stale_authority_stripped,
            "delegation_issues": list(self.delegation_issues),
            "changed_ha_entities": list(self.changed_ha_entities),
            "plan_breakdown": dict(self.plan_breakdown) if self.plan_breakdown else None,
            "long_horizon_reports": [dict(r) for r in self.long_horizon_reports],
            "explanation": self.explanation,
            "ts": self.ts,
        }


def resume_explanation(decision: ResumeDecision) -> str:
    """Render a concise human-readable explanation of why JARVIS resumed,
    asked for confirmation, re-planned, or abandoned (#M5)."""
    verb = {
        RESUME_SAFE: "Resuming",
        RESUME_CONFIRM: "Asking for confirmation before resuming",
        RESUME_REPLAN: "Re-planning before resuming",
        RESUME_ABANDON: "Abandoning prior task",
    }.get(decision.classification, f"Resume decision ({decision.classification})")
    reason_str = "; ".join(decision.reasons) if decision.reasons else "state consistent"
    unc_str = (
        f" Uncertainty: {'; '.join(decision.uncertainty)}."
        if decision.uncertainty else ""
    )
    return (
        f"{verb} (confidence {decision.confidence:.0%}): {reason_str}.{unc_str}"
    )


def evaluate_resume(
    state: Optional[AgencyState],
    *,
    live_cognitive: Optional[CognitiveContext] = None,
    expected_ha_state: Optional[Mapping[str, Any]] = None,
    live_ha_state: Optional[Mapping[str, Any]] = None,
    journal_steps: Optional[Iterable[Any]] = None,
    long_horizon_pairs: Optional[Iterable[Tuple[Any, Any]]] = None,
    identity_meta: Optional[Mapping[str, Any]] = None,
    authority_meta: Optional[Mapping[str, Any]] = None,
    delegations: Optional[Iterable[Mapping[str, Any]]] = None,
    now: Optional[float] = None,
    max_snapshot_age: float = 3600.0,
) -> ResumeDecision:
    """Classify post-restart recovery as ``safe_to_resume``, ``confirm``,
    ``replan``, or ``abandon`` (#M5).

    Enforces:
    - Never restores expired/stale identity or authority as valid permission.
    - Checks delegation authority, budget, and expiry before resumption.
    - Detects changed live HA state and triggers replanning.
    - Classifies journaled plan steps (completed/failed/uncertain/pending) and
      prevents blind replay of non-idempotent steps.
    - Reconciles long-horizon milestones against actual task state.
    - Emits confidence, uncertainty, and an explicit explanation.
    """
    from . import journal as _kjournal
    from . import long_horizon as _klh

    ts = float(now if now is not None else time.time())
    if state is None:
        d = ResumeDecision(
            classification=RESUME_ABANDON,
            reasons=("no readable prior snapshot",),
            confidence=1.0,
            uncertainty=("prior cognitive state unavailable",),
            ts=ts,
        )
        return ResumeDecision(**{**d.__dict__, "explanation": resume_explanation(d)})

    reasons: List[str] = []
    uncertainty: List[str] = []
    delegation_issues: List[str] = []
    changed_entities: List[str] = []
    stale_id_stripped = False
    stale_auth_stripped = False
    confidence = 1.0

    # 1. Snapshot freshness & completeness check
    age = max(0.0, ts - float(state.captured_ts or 0.0))
    if max_snapshot_age > 0 and age > max_snapshot_age:
        reasons.append(f"snapshot stale ({int(age)}s old)")
        uncertainty.append("world state may have drifted while offline")
        confidence -= 0.25
    if isinstance(state.meta, Mapping):
        comp = state.meta.get("completeness")
        if isinstance(comp, (int, float)) and comp < 0.5:
            uncertainty.append(f"partial cognitive snapshot ({comp:.0%} complete)")
            confidence -= 0.15

    # 2. Identity freshness: NEVER restore expired or cached authentication as valid
    id_info = dict(identity_meta or {})
    if id_info:
        exp = float(id_info.get("expires_at", 0.0) or 0.0)
        if id_info.get("authenticated") or (exp and exp <= ts):
            stale_id_stripped = True
            reasons.append("restored identity expired or unverified; authentication stripped")
            uncertainty.append("requester must re-authenticate for security actions")
            confidence -= 0.2
    elif state.cognitive and state.cognitive.identity and age > 300.0:
        stale_id_stripped = True
        uncertainty.append("prior identity hint is stale and not valid as authentication")
        confidence -= 0.1

    # 3. Authority freshness: NEVER restore stale authority grant as valid permission
    auth_info = dict(authority_meta or {})
    if auth_info:
        exp = float(auth_info.get("expires_at", 0.0) or 0.0)
        if auth_info.get("revoked") or (exp and exp <= ts) or not auth_info.get("valid", True):
            stale_auth_stripped = True
            reasons.append("prior authority grant expired or revoked; stripped")
            uncertainty.append("re-authorization required before acting")
            confidence -= 0.25

    # 4. Delegation authority, budget, and expiry checks
    for idx, dlg in enumerate(delegations or ()):
        if not isinstance(dlg, Mapping):
            continue
        did = str(dlg.get("id") or f"delegation-{idx}")
        exp = float(dlg.get("expires_at", 0.0) or 0.0)
        budget_rem = dlg.get("budget_remaining", 1)
        if dlg.get("revoked"):
            delegation_issues.append(f"{did}: revoked")
        elif exp and exp <= ts:
            delegation_issues.append(f"{did}: expired")
        elif not dlg.get("authority_valid", True):
            delegation_issues.append(f"{did}: invalid authority")
        elif isinstance(budget_rem, (int, float)) and budget_rem <= 0:
            delegation_issues.append(f"{did}: budget exhausted")
    if delegation_issues:
        reasons.append(f"delegation check failed ({', '.join(delegation_issues)})")
        confidence -= 0.25

    # 5. Live HA state reconciliation
    exp_ha = dict(expected_ha_state or {})
    cur_ha = dict(live_ha_state or {})
    for ent, expected_val in exp_ha.items():
        if ent in cur_ha and cur_ha[ent] != expected_val:
            changed_entities.append(f"{ent}: {expected_val}->{cur_ha[ent]}")
    if changed_entities:
        reasons.append(f"live HA state changed ({', '.join(changed_entities)})")
        confidence -= 0.25

    # 6. Plan step breakdown (completed, failed, uncertain, pending)
    breakdown_dict: Optional[Dict[str, Any]] = None
    has_non_idempotent_uncertain = False
    has_failed_steps = False
    if journal_steps is not None:
        bd = _kjournal.classify_plan_steps(journal_steps)
        breakdown_dict = bd.to_dict()
        has_failed_steps = bd.has_failed
        for st in bd.uncertain:
            if not _kjournal.is_step_recoverable(st):
                has_non_idempotent_uncertain = True
        if bd.uncertain:
            uncertainty.append(f"{len(bd.uncertain)} in-flight/unverified step(s)")
            confidence -= 0.15
        if has_non_idempotent_uncertain:
            reasons.append("non-idempotent uncertain step(s) cannot be blindly repeated")
            confidence -= 0.15
        if has_failed_steps:
            reasons.append(f"{len(bd.failed)} plan step(s) failed")
            confidence -= 0.2

    # 7. Long-horizon milestone reconciliation
    lh_reports: List[Dict[str, Any]] = []
    lh_needs_replan = False
    for persisted_g, live_g in (long_horizon_pairs or ()):
        rep = _klh.reconcile_goal(persisted_g, live_g, now=ts)
        lh_reports.append(rep.to_dict())
        if rep.needs_replan:
            lh_needs_replan = True
            reasons.append(f"long-horizon goal {rep.goal_id} drifted or vanished")
            confidence -= 0.2

    # 8. Cognitive context diff (if live_cognitive supplied)
    if live_cognitive is not None and state.cognitive is not None:
        cog_rep = reconcile_cognitive(state.cognitive, live_cognitive)
        if cog_rep.changed:
            uncertainty.append(f"cognitive fields changed: {', '.join(cog_rep.changed)}")
            confidence -= 0.1

    # 9. Classify recovery outcome (strictest applicable class wins)
    if age > max_snapshot_age * 4 and not state.commitments:
        classification = RESUME_ABANDON
    elif changed_entities or has_failed_steps or lh_needs_replan:
        classification = RESUME_REPLAN
    elif stale_auth_stripped or delegation_issues or has_non_idempotent_uncertain or stale_id_stripped:
        classification = RESUME_CONFIRM
    else:
        classification = RESUME_SAFE
        if not reasons:
            reasons.append("prior commitments and world state are consistent")

    confidence = max(0.05, min(1.0, round(confidence, 4)))
    prelim = ResumeDecision(
        classification=classification,
        reasons=tuple(reasons),
        confidence=confidence,
        uncertainty=tuple(uncertainty),
        stale_identity_stripped=stale_id_stripped,
        stale_authority_stripped=stale_auth_stripped,
        delegation_issues=tuple(delegation_issues),
        changed_ha_entities=tuple(changed_entities),
        plan_breakdown=breakdown_dict,
        long_horizon_reports=tuple(lh_reports),
        ts=ts,
    )
    return ResumeDecision(**{**prelim.__dict__, "explanation": resume_explanation(prelim)})

