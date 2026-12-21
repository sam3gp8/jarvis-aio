"""Omnipresent multimodal presence continuity (roadmap Phase AA) — pure primitive.

Unify voice / vision / text / panel / satellites into one coherent presence. The
deep concept is **presence continuity, not a UI layer**: if a conversation starts
on voice and the user walks to another room (voice → mobile → HUD), it is the
*same interaction*. So a :class:`Surface` carries interaction identity, and a
single cross-surface :func:`arbitrate` decides which ONE surface emits a given
utterance — so one notification is announced once, never N times across N
surfaces, and a muted surface is honored everywhere. An :class:`Interaction`
survives a :func:`handoff` between surfaces, keeping its id.

Pure: no Home Assistant import, no I/O, no clock — surfaces are injected and
arbitration/handoff are total, deterministic derivations. A live binder (the
surface registry + the announcement path) wires real surfaces on at the shadow
rung; nothing live consumes it yet.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

VOICE = "voice"
MOBILE = "mobile"
HUD = "hud"
PANEL = "panel"
SATELLITE = "satellite"
TEXT = "text"
KINDS = (VOICE, MOBILE, HUD, PANEL, SATELLITE, TEXT)

# Default attention preference when no surface is explicitly focused
# (lower = preferred). An on-wall HUD/panel the user is at beats a background
# satellite; a per-surface `priority` override wins over this default.
_RANK = {HUD: 0, PANEL: 1, VOICE: 2, MOBILE: 3, SATELLITE: 4, TEXT: 5}


def _norm_kind(value) -> str:
    v = str(value or "").strip().lower()
    return v if v in KINDS else TEXT


@dataclass(frozen=True)
class Surface:
    """One place JARVIS can speak to / hear from a person. ``focused`` means it
    currently owns the interaction's attention; ``present`` means a person is
    attending it; ``muted`` excludes it from emitting. Optional ``area``,
    ``audience``, and ``authorized_users`` enable privacy/audience-aware
    arbitration (#M9)."""

    surface_id: str
    kind: str = TEXT
    present: bool = False
    muted: bool = False
    focused: bool = False
    priority: Optional[int] = None     # override; lower = preferred
    interaction_id: str = ""
    area: str = ""
    audience: tuple = ()
    authorized_users: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "surface_id", str(self.surface_id or "").strip())
        object.__setattr__(self, "kind", _norm_kind(self.kind))
        object.__setattr__(self, "present", bool(self.present))
        object.__setattr__(self, "muted", bool(self.muted))
        object.__setattr__(self, "focused", bool(self.focused))
        object.__setattr__(self, "interaction_id", str(self.interaction_id or ""))
        object.__setattr__(self, "area", str(self.area or "").strip())
        object.__setattr__(self, "audience", tuple(str(u).strip().lower() for u in (self.audience or ()) if str(u).strip()))
        object.__setattr__(self, "authorized_users", tuple(str(u).strip().lower() for u in (self.authorized_users or ()) if str(u).strip()))

    @property
    def eff_priority(self) -> int:
        """Effective attention priority (override, else the kind's default rank)."""
        if self.priority is not None:
            try:
                return int(self.priority)
            except (TypeError, ValueError):
                pass
        return _RANK.get(self.kind, 99)

    def allows_restricted(self, subject: str) -> bool:
        """Fail-closed privacy/audience guard (#M9): True only when the surface
        is unmuted, the ``subject`` is explicitly authorized on it, and no
        unauthorized bystander is in ``audience``."""
        if self.muted or not self.present:
            return False
        subj = str(subject or "").strip().lower()
        if not subj:
            return False
        if not self.authorized_users or subj not in self.authorized_users:
            return False
        if self.audience:
            # Every person in the room must be the subject (or explicitly authorized).
            allowed = set(self.authorized_users) | {subj}
            if any(person not in allowed for person in self.audience):
                return False
        return True

    def to_dict(self) -> dict:
        return {"surface_id": self.surface_id, "kind": self.kind,
                "present": self.present, "muted": self.muted,
                "focused": self.focused, "eff_priority": self.eff_priority,
                "interaction_id": self.interaction_id}


def _eligible(surfaces) -> List[Surface]:
    return [s for s in (surfaces or [])
            if isinstance(s, Surface) and s.surface_id and s.present and not s.muted]


def arbitrate(surfaces) -> Optional[Surface]:
    """The ONE surface that should emit, so a notification is announced once. A
    muted or not-present surface never wins; a *focused* surface wins over mere
    presence; otherwise the lowest effective priority wins, tie-broken by
    ``surface_id``. Returns ``None`` when nothing is eligible — stay silent rather
    than guess. Total; never raises."""
    elig = _eligible(surfaces)
    if not elig:
        return None
    return sorted(elig, key=lambda s: (0 if s.focused else 1, s.eff_priority, s.surface_id))[0]


def would_double_announce(surfaces) -> bool:
    """True when more than one surface would naively speak — i.e. arbitration is
    doing real work (without it, N surfaces double-announce). Total."""
    return len(_eligible(surfaces)) > 1


def muted_surfaces(surfaces) -> List[str]:
    """Ids of surfaces that are muted — honored everywhere, so a notification is
    suppressed on each. Total."""
    return [s.surface_id for s in (surfaces or [])
            if isinstance(s, Surface) and s.surface_id and s.muted]


@dataclass(frozen=True)
class Interaction:
    """One conversation/notification thread, identified independently of the
    surface carrying it so it can move between surfaces and preserve
    ``interaction_id``, ``requester``, and ``intent`` (#M9)."""

    interaction_id: str
    surface_id: str
    previous_surface_id: str = ""
    handoffs: int = 0
    requester: str = ""
    intent: str = ""

    def __post_init__(self):
        object.__setattr__(self, "interaction_id", str(self.interaction_id or "").strip())
        object.__setattr__(self, "surface_id", str(self.surface_id or "").strip())
        object.__setattr__(self, "previous_surface_id", str(self.previous_surface_id or ""))
        object.__setattr__(self, "handoffs", max(0, int(self.handoffs or 0)))
        object.__setattr__(self, "requester", str(self.requester or "").strip())
        object.__setattr__(self, "intent", str(self.intent or "").strip())

    def to_dict(self) -> dict:
        d = {"interaction_id": self.interaction_id, "surface_id": self.surface_id,
             "previous_surface_id": self.previous_surface_id, "handoffs": self.handoffs}
        if self.requester:
            d["requester"] = self.requester
        if self.intent:
            d["intent"] = self.intent
        return d


def start_interaction(
    interaction_id: str,
    surface_id: str,
    *,
    requester: str = "",
    intent: str = "",
) -> Interaction:
    """Begin an interaction on a surface. Pure constructor."""
    return Interaction(
        interaction_id=interaction_id,
        surface_id=surface_id,
        requester=requester,
        intent=intent,
    )


def handoff(interaction: Interaction, to_surface_id: str) -> Interaction:
    """Move an interaction to a new surface, **preserving its id, requester,
    and intent** — the same interaction survives the surface change
    (voice → mobile → HUD). Returns a NEW Interaction; a no-op handoff (same
    surface) still returns an equivalent value without counting a handoff."""
    if not isinstance(interaction, Interaction):
        return start_interaction("", str(to_surface_id or ""))
    to = str(to_surface_id or "").strip()
    if not to or to == interaction.surface_id:
        return interaction
    return Interaction(
        interaction_id=interaction.interaction_id,
        surface_id=to,
        previous_surface_id=interaction.surface_id,
        handoffs=interaction.handoffs + 1,
        requester=interaction.requester,
        intent=interaction.intent,
    )


def is_same_interaction(a: Optional[Interaction], b: Optional[Interaction]) -> bool:
    """Whether two interaction handles are the same ongoing interaction — the
    continuity test a surface handoff must preserve. Total."""
    return bool(a) and bool(b) and bool(a.interaction_id) and a.interaction_id == b.interaction_id


def summarize(surfaces) -> dict:
    """Compact roll-up for logging/diagnostics. Never raises."""
    ss = [s for s in (surfaces or []) if isinstance(s, Surface)]
    winner = arbitrate(ss)
    return {
        "surfaces": len(ss),
        "present": sum(1 for s in ss if s.present),
        "muted": len(muted_surfaces(ss)),
        "would_double_announce": would_double_announce(ss),
        "emit_on": winner.surface_id if winner else None,
    }


class DeliveryArbiter:
    """Thread-safe cross-surface delivery arbiter (#M9): guarantees each
    ``event_id`` is announced at most once across surfaces and enforces mute +
    restricted audience/privacy rules."""

    def __init__(self, *, max_seen: int = 500) -> None:
        import threading
        from collections import deque
        self._lock = threading.Lock()
        self._max_seen = max(1, int(max_seen))
        self._seen_order = deque(maxlen=self._max_seen)
        self._seen_set: set = set()

    def arbitrate_delivery(
        self,
        event_id: str,
        surfaces,
        *,
        restricted: bool = False,
        subject: str = "",
    ) -> Optional[Surface]:
        """Select at most ONE surface for ``event_id``. Returns ``None`` if
        ``event_id`` was already delivered or no eligible/authorized surface
        exists."""
        eid = str(event_id or "").strip()
        with self._lock:
            if eid and eid in self._seen_set:
                return None
            candidates = _eligible(surfaces)
            if restricted:
                candidates = [s for s in candidates if s.allows_restricted(subject)]
            winner = arbitrate(candidates)
            if winner is not None and eid:
                if len(self._seen_order) == self._max_seen:
                    oldest = self._seen_order[0]
                    self._seen_set.discard(oldest)
                self._seen_order.append(eid)
                self._seen_set.add(eid)
            return winner

