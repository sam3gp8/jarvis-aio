"""When a scheduled briefing is due (v6.78.0 schedule, weekend times #124).

Pure logic, no Home Assistant imports, so it can be unit-tested headless. The
scheduler in __init__ calls due_briefings() once a minute with the live config
getter, so a time changed in the panel applies at once, without a restart.

Weekend handling: with ``briefing_weekend_separate`` on, Saturday and Sunday use
``briefing_<kind>_time_weekend``; a blank or invalid weekend time falls back to
the weekday time, so turning the option on never silences a briefing.
"""
from __future__ import annotations

from typing import Any, Callable

KINDS = ("morning", "evening")
DEFAULT_TIMES = {"morning": "07:30", "evening": "19:30"}
WEEKEND_DAYS = (5, 6)   # datetime.weekday(): Saturday, Sunday


def parse_hhmm(value: Any) -> tuple[int, int] | None:
    """'HH:MM' → (h, m); None when blank or not a valid clock time."""
    try:
        h, m = str(value).strip().split(":")[:2]
        h, m = int(h), int(m)
    except (ValueError, TypeError):
        return None
    if 0 <= h <= 23 and 0 <= m <= 59:
        return h, m
    return None


def briefing_time(kind: str, weekday: int, cfg: Callable[[str, Any], Any]) -> tuple[int, int]:
    """The (hour, minute) the *kind* briefing runs on a day with this weekday."""
    default = parse_hhmm(DEFAULT_TIMES[kind])
    base = parse_hhmm(cfg(f"briefing_{kind}_time", DEFAULT_TIMES[kind])) or default
    if weekday in WEEKEND_DAYS and bool(cfg("briefing_weekend_separate", False)):
        return parse_hhmm(cfg(f"briefing_{kind}_time_weekend", "")) or base
    return base


def due_briefings(hour: int, minute: int, weekday: int,
                  cfg: Callable[[str, Any], Any]) -> list[str]:
    """Kinds whose scheduled time is this minute. Enabled-ness and presence are
    checked by the runner, so a disabled briefing is filtered there."""
    return [k for k in KINDS if briefing_time(k, weekday, cfg) == (hour, minute)]
