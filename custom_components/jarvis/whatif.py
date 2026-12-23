"""
JARVIS household what-if (MCU-GCR-002, M20 — household what-if; gap 15).

Estimate the energy and comfort effect of a thermostat setback — "drop the heat
3 degrees tonight" — from the house's *own* recorder history and outdoor
temperature. The answer is a **range** with the **data window** behind it, every
claim **typed** with M11's claim typing (observation / inference / prediction),
and the change is **never applied**: JARVIS only offers to make it through its
normal, confirmed authority.

Design rules this module holds to:

* **Read-only and offline.** The estimate is a deterministic derivation over
  recorded temperatures; it works with every LLM provider down and changes
  nothing. There is no ``services.async_call`` here — the actuation kernel's
  bypass ledger is untouched; ``what_if`` is a read-only agent tool.
* **Honest about uncertainty.** Every answer carries a low/high range and its
  data window. Too little history yields ``enough_data: False`` ("not enough
  data"), never a fabricated number.
* **Grounded in the house, not a model of someone else's house.** The heating
  demand is read as degree-hours of gap between the thermostat's setpoint and the
  home's recorded outdoor temperature. A setback shrinks that gap; the saving is
  bounded between an optimistic hold and a reheat-discounted recovery.
* **Portable.** No entity id is baked in — the thermostat and the outdoor
  temperature source are auto-detected (or set by the owner), exclusions honoured.
* **Suggestion-first.** A what-if never actuates; it returns an offer the owner
  confirms through the normal thermostat control.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# Reheating the thermal mass at the end of a setback reclaims some of the saved
# energy, so the realised saving is below the naive "held the lower target the
# whole window" figure. The retained fraction grows with the window length
# (a longer setback dilutes a fixed reheat cost): retained = w / (w + REHEAT_H).
REHEAT_HOURS = 1.5

DEFAULT_MIN_HOURS = 48          # need at least this much outdoor history to answer
_MIN_SAMPLES = 6                # and at least this many readings
_LOOKBACK_HOURS = 168.0         # how much outdoor history to characterise (7 days)
_MAX_SERIES_ROWS = 5000

_DEAD = {"unknown", "unavailable", "none", "", None}

# Words that, in an entity id or name, mark an *outdoor* temperature source.
_OUTDOOR_WORDS = ("outdoor", "outside", "exterior", "ambient", "external", "garden",
                  "yard", "patio", "balcony", "roof")


# ── config ───────────────────────────────────────────────────────────────────

def _opt(hass, key: str, default=None):
    try:
        from .const import DOMAIN
        for data in (hass.data.get(DOMAIN, {}) or {}).values() if hass else ():
            rc = data.get("runtime_config") if isinstance(data, dict) else None
            if isinstance(rc, dict) and rc.get(key) not in (None, ""):
                return rc[key]
    except Exception:
        pass
    try:
        from . import jarvis_config
        v = jarvis_config.get(key, None)
        return default if v in (None, "") else v
    except Exception:
        return default


def _as_bool(v, default: bool = False) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _first_entity(v) -> Optional[str]:
    """The owner's entity picker saves a list; a what-if reasons about one
    thermostat / one outdoor source, so take the first entry."""
    if isinstance(v, (list, tuple)):
        for x in v:
            if str(x or "").strip():
                return str(x).strip()
        return None
    s = str(v or "").strip()
    return s or None


def _as_int(v, default: int, lo: int, hi: int) -> int:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return default
    return lo if n < lo else hi if n > hi else n


def whatif_enabled(hass) -> bool:
    """On by default — a what-if is a benign, owner-initiated read-only estimate."""
    return _as_bool(_opt(hass, "whatif_enabled", True), True)


def min_hours(hass) -> int:
    return _as_int(_opt(hass, "whatif_min_hours", DEFAULT_MIN_HOURS),
                   DEFAULT_MIN_HOURS, 6, 720)


# ── numeric helpers ─────────────────────────────────────────────────────────

def _num(v) -> Optional[float]:
    if v is None or (isinstance(v, str) and v.strip().lower() in _DEAD):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _mean(xs) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return (sum(xs) / len(xs)) if xs else None


def _round(x, nd=1):
    try:
        return round(float(x), nd)
    except (TypeError, ValueError):
        return x


# ── natural-language setback parse (deterministic, best-effort) ──────────────

_DELTA_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:°|degrees?|deg\b|℃|℉)", re.I)
# "…by 2…" when no explicit degree word is present (e.g. "lower it by 2").
_BY_RE = re.compile(r"\bby\s+(\d+(?:\.\d+)?)\b", re.I)
_HOURS_RE = re.compile(r"(?:for\s+)?(\d+(?:\.\d+)?)\s*(?:h\b|hr|hrs|hour|hours)", re.I)
_RAISE_RE = re.compile(r"\b(raise|bump|turn up|increase|warmer|boost)\b", re.I)
_LOWER_RE = re.compile(r"\b(drop|lower|reduce|turn down|setback|cooler|cut)\b", re.I)
# A few spoken windows → hours.
_WINDOW_WORDS = (
    (re.compile(r"\bovernight\b", re.I), 8.0),
    (re.compile(r"\btonight\b", re.I), 8.0),
    (re.compile(r"\ball day\b", re.I), 10.0),
    (re.compile(r"\bwhile (?:we(?:'re| are)?|i(?:'m| am)?) (?:out|away|at work)\b", re.I), 8.0),
)


def parse_setback(text: str) -> dict:
    """Best-effort extraction of {delta, hours, direction} from a phrase like
    'drop the heat 3 degrees tonight' or 'lower the thermostat by 2 for 8 hours'.
    Missing fields come back as None; direction defaults to 'lower'."""
    t = str(text or "")
    delta = None
    m = _DELTA_RE.search(t)
    if m:
        delta = _num(m.group(1))
    if delta is None:
        m = _BY_RE.search(t)
        if m:
            delta = _num(m.group(1))
    hours = None
    m = _HOURS_RE.search(t)
    if m:
        hours = _num(m.group(1))
    if hours is None:
        for rx, h in _WINDOW_WORDS:
            if rx.search(t):
                hours = h
                break
    direction = "raise" if (_RAISE_RE.search(t) and not _LOWER_RE.search(t)) else "lower"
    return {"delta": delta, "hours": hours, "direction": direction}


_HOUR_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", re.I)


def parse_hour(text) -> Optional[int]:
    """Best-effort hour-of-day (0–23) from '2am', '14:00', '6 pm', or a bare hour.
    Returns None if nothing parses."""
    if isinstance(text, (int, float)):
        h = int(text)
        return h % 24 if 0 <= h <= 23 else None
    t = str(text or "").strip().lower()
    if not t:
        return None
    if "midnight" in t:
        return 0
    if "noon" in t or "midday" in t:
        return 12
    m = _HOUR_RE.search(t)
    if not m:
        return None
    try:
        h = int(m.group(1))
    except (TypeError, ValueError):
        return None
    ap = (m.group(3) or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    return h % 24 if 0 <= h <= 23 else None


# ── entity resolution (HA-facing, thin) ──────────────────────────────────────

def _looks_outdoor(eid: str, name: str) -> bool:
    blob = (str(eid) + " " + str(name)).lower()
    return any(w in blob for w in _OUTDOOR_WORDS)


def thermostat(hass, prefer: Optional[str] = None):
    """The climate entity to reason about: the owner's explicit pick, else the
    first climate.* that is actively heating/has a setpoint. Returns the State or
    None."""
    try:
        if prefer:
            st = hass.states.get(prefer)
            if st is not None:
                return st
        climates = [s for s in hass.states.async_all("climate")]
    except Exception:
        return None
    # Prefer one that exposes a numeric target temperature and current temp.
    best = None
    for s in climates:
        a = s.attributes or {}
        if _num(a.get("temperature")) is not None:
            if _num(a.get("current_temperature")) is not None:
                return s
            best = best or s
    return best or (climates[0] if climates else None)


def outdoor_source(hass, prefer: Optional[str] = None):
    """Resolve an outdoor temperature source. Returns (entity_id, attr) where
    attr is None for a sensor whose state is the temperature, or 'temperature'
    for a weather.* entity that carries it as an attribute. None if nothing fits."""
    try:
        from . import outdoor as _outdoor
    except Exception:
        _outdoor = None
    try:
        from . import entity_filter as _ef
    except Exception:
        _ef = None

    def excluded(eid: str) -> bool:
        try:
            return bool(_ef and _ef.is_excluded(hass, eid))
        except Exception:
            return False

    if prefer:
        st = hass.states.get(prefer) if hass else None
        if st is not None:
            attr = None if prefer.split(".")[0] == "sensor" else "temperature"
            return (prefer, attr)

    try:
        states = list(hass.states.async_all())
    except Exception:
        return None

    # 1) a temperature sensor that looks outdoor, or that outdoor.py marks outdoor.
    sensor_hit = None
    for s in states:
        if s.entity_id.split(".")[0] != "sensor" or excluded(s.entity_id):
            continue
        a = s.attributes or {}
        if str(a.get("device_class", "")).lower() != "temperature":
            continue
        if _num(s.state) is None:
            continue
        name = a.get("friendly_name", "")
        is_out = _looks_outdoor(s.entity_id, name)
        if not is_out and _outdoor is not None:
            try:
                is_out = bool(_outdoor.is_outdoor(hass, s.entity_id))
            except Exception:
                is_out = False
        if is_out:
            return (s.entity_id, None)
        sensor_hit = sensor_hit or None  # keep looking for an explicit outdoor one
    # 2) a weather entity's temperature attribute.
    for s in states:
        if s.entity_id.split(".")[0] != "weather" or excluded(s.entity_id):
            continue
        if _num((s.attributes or {}).get("temperature")) is not None:
            return (s.entity_id, "temperature")
    return None


async def read_series(hass, entity_id: str, hours: float, *, attr: Optional[str] = None,
                      fetch=None) -> list:
    """Numeric recorder series for `entity_id` over the last `hours`, as a list of
    (ts_epoch, value) sorted ascending. `attr` reads that attribute instead of the
    state. `fetch` is an injectable seam (tests): a callable(start, end, ids,
    need_attrs) -> {eid: [state-like,...]}. Never raises → [] on failure."""
    if not entity_id:
        return []
    try:
        hours = max(0.1, min(float(hours), 24 * 40))
    except Exception:
        hours = _LOOKBACK_HOURS

    if fetch is None:
        try:
            from homeassistant.components.recorder import get_instance, history
            from homeassistant.util import dt as dt_util
        except Exception:
            return []
        end = dt_util.utcnow()
        start = end - _timedelta(hours)

        def _default_fetch(start_, end_, ids_, need_attrs):
            return history.get_significant_states(
                hass, start_, end_, ids_,
                minimal_response=not need_attrs, no_attributes=not need_attrs)

        try:
            raw = await get_instance(hass).async_add_executor_job(
                _default_fetch, start, end, [entity_id], attr is not None)
        except Exception as exc:
            _LOGGER.debug("whatif: history fetch failed: %s", exc)
            return []
    else:
        now = time.time()
        try:
            raw = fetch(now - hours * 3600.0, now, [entity_id], attr is not None)
        except Exception:
            return []

    rows = (raw or {}).get(entity_id) if isinstance(raw, dict) else None
    if not rows:
        return []
    out: list = []
    for s in rows:
        try:
            if attr is None:
                val = _num(getattr(s, "state", None) if not isinstance(s, dict) else s.get("state"))
            else:
                a = getattr(s, "attributes", None)
                if a is None and isinstance(s, dict):
                    a = s.get("attributes")
                val = _num((a or {}).get(attr))
            if val is None:
                continue
            when = (getattr(s, "last_changed", None) or getattr(s, "last_updated", None)
                    if not isinstance(s, dict)
                    else s.get("last_changed") or s.get("last_updated"))
            ts = _to_epoch(when)
            if ts is None:
                continue
            out.append((ts, val))
        except Exception:
            continue
    out.sort(key=lambda r: r[0])
    return out[-_MAX_SERIES_ROWS:]


def _timedelta(hours):
    from datetime import timedelta
    return timedelta(hours=hours)


def _to_epoch(when) -> Optional[float]:
    if when is None:
        return None
    if isinstance(when, (int, float)):
        return float(when)
    try:
        return when.timestamp()
    except Exception:
        pass
    try:
        from homeassistant.util import dt as dt_util
        return dt_util.parse_datetime(str(when)).timestamp()
    except Exception:
        return None


# ── the estimator core (PURE — no hass, no clock, no I/O) ─────────────────────

def estimate_setback(*, outdoor_series: list, setpoint: float, delta: float,
                     window_hours: float, direction: str = "lower",
                     min_history_hours: float = DEFAULT_MIN_HOURS,
                     min_samples: int = _MIN_SAMPLES, unit: str = "°") -> dict:
    """Deterministic estimate of a thermostat change's effect, from an outdoor
    temperature history. Pure and total: pass the numeric series and the numbers,
    get a result dict. The energy figure is the % change in *heating demand during
    the change's window*, bounded [reheat-discounted, optimistic].

    Returns on success:
      {enough_data: True, direction, delta, unit, window_hours,
       energy: {low_pct, high_pct, more_or_less},
       comfort: {settles_at, back_to},
       data_window: {hours, samples, mean_outdoor, min_outdoor, max_outdoor},
       claims: [Finding dicts], offer: {...}, message}
    or {enough_data: False, reason, message} when history is too thin.
    """
    sp = _num(setpoint)
    d = _num(delta)
    w = _num(window_hours)
    if sp is None or d is None or d <= 0 or w is None or w <= 0:
        return {"enough_data": False, "reason": "bad_input",
                "message": "I need a thermostat setpoint, a change in degrees, "
                           "and a window to estimate that."}

    series = [(t, v) for (t, v) in (outdoor_series or []) if v is not None]
    samples = len(series)
    if samples < 2:
        return {"enough_data": False, "reason": "no_history",
                "message": "I don't have any recorded outdoor temperature to go on yet."}
    span_h = (series[-1][0] - series[0][0]) / 3600.0
    if span_h < float(min_history_hours) or samples < int(min_samples):
        return {
            "enough_data": False, "reason": "thin_history",
            "have_hours": _round(span_h), "need_hours": float(min_history_hours),
            "samples": samples,
            "message": ("Not enough data yet — I've only got about %s of outdoor "
                        "temperature history (I need at least %s). Give it a few "
                        "more days of recording." % (_fmt_dur(span_h),
                                                      _fmt_dur(min_history_hours))),
        }

    vals = [v for (_t, v) in series]
    mean_out = _mean(vals)
    lo_out, hi_out = min(vals), max(vals)

    # Heating "gap" — how far the house must be lifted above outdoor to hold a
    # target. Demand over the window ∝ gap. A setback lowers the target by `delta`
    # (a raise lifts it), changing the gap.
    signed = -d if direction == "raise" else d
    target_base = sp
    target_new = sp - signed            # lower → below setpoint; raise → above
    gap_base = max(0.0, target_base - mean_out)
    gap_new = max(0.0, target_new - mean_out)

    if gap_base <= 1e-9:
        # Outdoor is at/above the setpoint — essentially no heating to save.
        return {
            "enough_data": True, "direction": direction, "delta": d, "unit": unit,
            "window_hours": w,
            "energy": {"low_pct": 0, "high_pct": 0, "more_or_less": "less"},
            "comfort": {"settles_at": _round(target_new), "back_to": _round(sp)},
            "data_window": {"hours": _round(span_h), "samples": samples,
                            "mean_outdoor": _round(mean_out), "min_outdoor": _round(lo_out),
                            "max_outdoor": _round(hi_out)},
            "claims": [
                _finding("Over the last %s the outdoor temperature averaged %s%s."
                         % (_fmt_dur(span_h), _round(mean_out), unit),
                         "observation", 0.9, samples),
                _finding("That's already at or above your %s%s setpoint, so there's "
                         "little heating to cut." % (_round(sp), unit), "inference", 0.8),
            ],
            "offer": _offer(direction, target_new, unit, w),
            "message": ("It's about %s%s out — at or above your %s%s setpoint — so a "
                        "setback would save almost nothing right now."
                        % (_round(mean_out), unit, _round(sp), unit)),
        }

    # Fractional change in demand over the window. Optimistic = the house holds the
    # new target the whole window. Realised ≥ discounted by reheat recovery.
    frac_opt = (gap_base - gap_new) / gap_base          # +ve saving for a setback
    retained = w / (w + REHEAT_HOURS)
    frac_real = frac_opt * retained

    more_or_less = "less" if frac_opt >= 0 else "more"
    lo = min(abs(frac_real), abs(frac_opt))
    hi = max(abs(frac_real), abs(frac_opt))
    low_pct = int(round(max(0.0, min(1.0, lo)) * 100))
    high_pct = int(round(max(0.0, min(1.0, hi)) * 100))

    verb = "lower" if direction == "lower" else "raise"
    claims = [
        _finding("Over the last %s the outdoor temperature averaged %s%s "
                 "(range %s–%s%s, %d readings)."
                 % (_fmt_dur(span_h), _round(mean_out), unit, _round(lo_out),
                    _round(hi_out), unit, samples),
                 "observation", 0.9, samples),
        _finding("At your %s%s setpoint that's about %s%s of heating gap above "
                 "outdoor; %sing the target by %s%s moves it to %s%s."
                 % (_round(sp), unit, _round(gap_base), unit, verb, _round(d), unit,
                    _round(gap_new), unit),
                 "inference", 0.75),
        _finding("Over a %s window that should change heating energy by roughly "
                 "%d–%d%% %s for that window (the lower end allows for reheating "
                 "afterwards)." % (_fmt_dur(w), low_pct, high_pct, more_or_less),
                 "prediction", 0.6),
    ]
    return {
        "enough_data": True, "direction": direction, "delta": d, "unit": unit,
        "window_hours": w,
        "energy": {"low_pct": low_pct, "high_pct": high_pct, "more_or_less": more_or_less},
        "comfort": {"settles_at": _round(target_new), "back_to": _round(sp)},
        "data_window": {"hours": _round(span_h), "samples": samples,
                        "mean_outdoor": _round(mean_out), "min_outdoor": _round(lo_out),
                        "max_outdoor": _round(hi_out)},
        "claims": claims,
        "offer": _offer(direction, target_new, unit, w),
        "message": ("Based on the last %s of outdoor temperature, %sing the "
                    "thermostat %s%s for %s should use about %d–%d%% %s heating "
                    "for that window. The house would settle around %s%s, back to "
                    "%s%s after."
                    % (_fmt_dur(span_h), verb, _round(d), unit, _fmt_dur(w),
                       low_pct, high_pct, more_or_less, _round(target_new), unit,
                       _round(sp), unit)),
    }


def backtest_setback(*, outdoor_series: list, setpoint: float, delta: float,
                     window_hours: float, direction: str = "lower",
                     max_windows: int = 7, min_windows: int = 3,
                     min_before: int = 3) -> dict:
    """Replay the setback model on the house's own recent outdoor history and report
    how far its predictions landed from what the temperatures actually did.

    The model predicts a heating-demand change from the *mean* outdoor temperature.
    This carves the trailing history into consecutive `window_hours` chunks (newest
    first, up to `max_windows`). For each chunk the model's prediction uses the mean
    of every reading strictly BEFORE the chunk — what it would have known at the time
    — and the realised value uses the chunk's own mean. The spread of
    (predicted − actual) across the replayed chunks is an empirical error bound on
    the estimate, in percentage points of the saving.

    Pure and total. Returns {backtested: True, windows, mae_pct, bias_pct, band_pct}
    (bias_pct > 0 ⇒ the model reads high) or {backtested: False, reason[, windows]}.
    """
    sp = _num(setpoint)
    d = _num(delta)
    w = _num(window_hours)
    if sp is None or d is None or d <= 0 or w is None or w <= 0:
        return {"backtested": False, "reason": "bad_input"}
    series = [(t, _num(v)) for (t, v) in (outdoor_series or []) if _num(v) is not None]
    if len(series) < 2:
        return {"backtested": False, "reason": "no_history"}
    series.sort(key=lambda tv: tv[0])

    signed = -d if direction == "raise" else d
    target_new = sp - signed

    def _frac(mean_out):
        gap_base = max(0.0, sp - mean_out)
        if gap_base <= 1e-9:
            return 0.0
        gap_new = max(0.0, target_new - mean_out)
        return (gap_base - gap_new) / gap_base

    t_end = series[-1][0]
    win_s = w * 3600.0
    residuals = []
    for k in range(int(max_windows)):
        hi = t_end - k * win_s
        lo = hi - win_s
        inside = [v for (t, v) in series if lo <= t < hi]
        before = [v for (t, v) in series if t < lo]
        if len(before) < int(min_before) or not inside:
            break
        residuals.append(_frac(_mean(before)) - _frac(_mean(inside)))

    if len(residuals) < int(min_windows):
        return {"backtested": False, "reason": "insufficient_windows",
                "windows": len(residuals)}
    n = len(residuals)
    mae = sum(abs(r) for r in residuals) / n
    bias = sum(residuals) / n
    band = max(abs(r) for r in residuals)
    return {"backtested": True, "windows": n,
            "mae_pct": int(round(mae * 100)),
            "bias_pct": int(round(bias * 100)),
            "band_pct": int(round(band * 100))}


def estimate_load_shift(*, hourly: dict, appliance_watts, from_hour, to_hour,
                        peak_watts, total_span_hours, total_samples,
                        min_history_hours: float = DEFAULT_MIN_HOURS,
                        min_samples: int = _MIN_SAMPLES,
                        appliance_name: str = "that appliance") -> dict:
    """Deterministic estimate of moving an appliance's run from one hour of day to
    another, from the whole-home meter's history. Pure and total.

    `hourly` maps hour-of-day (0–23) → {"mean", "n", "lo", "hi"} of recorded
    whole-home watts in that hour. The effect is framed as peak-overlap: does the
    run push the home over its peak threshold at each time, and how much quieter is
    the target hour. Returns a range (the background-draw drop, low/high from the
    spread) with the data window, or enough_data: False when history is thin.
    """
    aw = _num(appliance_watts)
    if aw is None or aw <= 0:
        return {"enough_data": False, "reason": "no_appliance_power",
                "message": "I don't know how much power %s draws, so I can't "
                           "estimate moving it." % appliance_name}
    fh = parse_hour(from_hour) if not isinstance(from_hour, int) else (from_hour % 24)
    th = parse_hour(to_hour) if not isinstance(to_hour, int) else (to_hour % 24)
    if fh is None or th is None:
        return {"enough_data": False, "reason": "bad_hours",
                "message": "I need a time to move it from and a time to move it to."}

    if total_samples < int(min_samples) or (total_span_hours or 0) < float(min_history_hours):
        return {
            "enough_data": False, "reason": "thin_history",
            "have_hours": _round(total_span_hours), "need_hours": float(min_history_hours),
            "samples": total_samples,
            "message": ("Not enough data yet — I've only got about %s of whole-home "
                        "power history (I need at least %s)."
                        % (_fmt_dur(total_span_hours or 0), _fmt_dur(min_history_hours))),
        }

    bf = hourly.get(fh)
    bt = hourly.get(th)
    if not bf or not bt or bf.get("n", 0) < 1 or bt.get("n", 0) < 1:
        return {"enough_data": False, "reason": "no_hour_history",
                "message": "I don't have enough recorded power for those hours yet."}

    pk = _num(peak_watts)
    proj_from = bf["mean"] + aw
    proj_to = bt["mean"] + aw
    over_from = pk is not None and pk > 0 and proj_from >= pk
    over_to = pk is not None and pk > 0 and proj_to >= pk

    # The background-draw drop at the target hour, as a range from the spread.
    drop_mean = bf["mean"] - bt["mean"]
    drop_lo = bf.get("lo", bf["mean"]) - bt.get("hi", bt["mean"])
    drop_hi = bf.get("hi", bf["mean"]) - bt.get("lo", bt["mean"])
    lo, hi = sorted((drop_lo, drop_hi))

    quiet = sorted(((h, b["mean"]) for h, b in hourly.items() if b.get("n", 0) >= 1),
                   key=lambda x: x[1])[:3]
    quiet_hours = [h for h, _m in quiet]

    energy = {
        "appliance_watts": int(round(aw)),
        "home_now_w": int(round(bf["mean"])), "home_shifted_w": int(round(bt["mean"])),
        "draw_drop_w": {"low": int(round(lo)), "high": int(round(hi))},
        "over_peak_now": bool(over_from), "over_peak_shifted": bool(over_to),
        "peak_watts": int(round(pk)) if pk else None,
    }
    claims = [
        _finding("The whole-home draw averages about %dW around %s and %dW around "
                 "%s (from %s of history, %d readings)."
                 % (round(bf["mean"]), _fmt_hour(fh), round(bt["mean"]), _fmt_hour(th),
                    _fmt_dur(total_span_hours), total_samples),
                 "observation", 0.85, total_samples),
        _finding("Adding %s's ~%dW puts the home near %dW at %s vs %dW at %s%s."
                 % (appliance_name, round(aw), round(proj_from), _fmt_hour(fh),
                    round(proj_to), _fmt_hour(th),
                    (" (peak is %dW)" % round(pk)) if pk else ""),
                 "inference", 0.7),
    ]
    if over_from and not over_to:
        pred = ("Running it at %s likely keeps you under your peak, where %s risks "
                "crossing it — a good reason to shift." % (_fmt_hour(th), _fmt_hour(fh)))
    elif over_from and over_to:
        pred = ("Both times look likely to cross your peak; the shift alone won't "
                "fix that.")
    else:
        pred = ("Neither time looks likely to cross your peak; %s is the quieter "
                "window by about %d–%dW." % (_fmt_hour(th), max(0, int(round(lo))),
                                             max(0, int(round(hi)))))
    claims.append(_finding(pred, "prediction", 0.6))

    message = ("Around %s the home already draws ~%dW; at %s it's ~%dW. Moving %s "
               "(~%dW) to %s runs it in the quieter window — about %d–%dW less "
               "background draw alongside it%s."
               % (_fmt_hour(fh), round(bf["mean"]), _fmt_hour(th), round(bt["mean"]),
                  appliance_name, round(aw), _fmt_hour(th), max(0, int(round(lo))),
                  max(0, int(round(hi))),
                  (", and it avoids a likely peak" if (over_from and not over_to) else "")))

    return {
        "enough_data": True, "kind": "load_shift",
        "from_hour": fh, "to_hour": th, "appliance": appliance_name,
        "energy": energy,
        "quietest_hours": quiet_hours,
        "data_window": {"hours": _round(total_span_hours), "samples": total_samples},
        "claims": claims,
        "offer": {"apply": False, "action": "schedule_appliance",
                  "to_hour": th, "appliance": appliance_name,
                  "text": ("Want me to help you schedule %s for around %s? I'll only "
                           "set it up if you say so." % (appliance_name, _fmt_hour(th)))},
        "message": message,
    }


def backtest_load_shift(*, daily: dict, from_hour, to_hour, min_days: int = 3) -> dict:
    """Leave-one-day-out replay of the appliance-timing model. `daily` maps a day key
    → {hour: mean_watts}. For each recorded day that saw both the 'from' and 'to'
    hours, predict that day's background-draw drop from the OTHER days' means and
    compare it to the day's actual drop. The spread of the residuals is an empirical
    error bound (watts) on the drop. Pure and total.

    Returns {backtested: True, days, mae_w, band_w, bias_w} or
    {backtested: False, reason[, days]}.
    """
    fh = parse_hour(from_hour) if not isinstance(from_hour, int) else (from_hour % 24)
    th = parse_hour(to_hour) if not isinstance(to_hour, int) else (to_hour % 24)
    if fh is None or th is None:
        return {"backtested": False, "reason": "bad_hours"}
    rows = [(hh[fh], hh[th]) for _day, hh in sorted((daily or {}).items())
            if fh in hh and th in hh]
    if len(rows) < int(min_days):
        return {"backtested": False, "reason": "insufficient_days", "days": len(rows)}
    residuals = []
    for i, (f_i, t_i) in enumerate(rows):
        others = [r for j, r in enumerate(rows) if j != i]
        pred_drop = _mean([r[0] for r in others]) - _mean([r[1] for r in others])
        residuals.append(pred_drop - (f_i - t_i))
    n = len(residuals)
    return {"backtested": True, "days": n,
            "mae_w": int(round(sum(abs(r) for r in residuals) / n)),
            "band_w": int(round(max(abs(r) for r in residuals))),
            "bias_w": int(round(sum(residuals) / n))}


def _fmt_hour(h) -> str:
    try:
        h = int(h) % 24
    except (TypeError, ValueError):
        return str(h)
    if h == 0:
        return "midnight"
    if h == 12:
        return "noon"
    ap = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    return "%d%s" % (h12, ap)


def _offer(direction: str, target_new, unit, window_hours) -> dict:
    verb = "lower" if direction == "lower" else "raise"
    return {
        "apply": False,
        "action": "set_thermostat",
        "to": _round(target_new),
        "unit": unit,
        "text": ("Want me to %s the thermostat to %s%s for about %s? I'll change "
                 "it only if you tell me to."
                 % (verb, _round(target_new), unit, _fmt_dur(window_hours))),
    }


# M11 claim typing — the kernel's inquiry primitive defines this exact vocabulary
# (fact / observation / inference / prediction / hypothesis / recommendation).
# A what-if only needs the vocabulary, not the engine, so the labels are used
# directly rather than wiring inquiry in as a live consumer.
_CLAIM_TYPES = ("fact", "observation", "inference", "prediction", "hypothesis",
                "recommendation")


def _finding(claim: str, claim_type: str, confidence: float, samples: Optional[int] = None) -> dict:
    """A claim-typed finding (M11 provenance) as a plain dict: the claim, its
    epistemic type, the source, a confidence, and its evidence."""
    ct = str(claim_type or "").strip().lower()
    if ct not in _CLAIM_TYPES:
        ct = "hypothesis"      # fail toward the weakest grounding, like inquiry
    try:
        conf = float(confidence)
    except (TypeError, ValueError):
        conf = 0.5
    conf = 0.0 if conf < 0.0 else 1.0 if conf > 1.0 else conf
    return {"claim": str(claim).strip(), "claim_type": ct, "source": "whatif",
            "confidence": conf,
            "evidence": (["%d readings" % samples] if samples else [])}


def _fmt_dur(hours) -> str:
    try:
        h = float(hours)
    except (TypeError, ValueError):
        return str(hours)
    if h >= 48:
        return "%d days" % round(h / 24.0)
    if h >= 1:
        return "%d hours" % round(h) if h != 1 else "1 hour"
    return "%d minutes" % round(h * 60)


# ── HA entry point ────────────────────────────────────────────────────────────

async def estimate(hass, *, delta_degrees=None, hours=None, direction: str = "lower",
                   change: str = "", now: Optional[float] = None, read=None) -> dict:
    """Resolve the thermostat + outdoor source, read the recorder, and estimate the
    effect of the change. Read-only — never actuates. Never raises."""
    if not whatif_enabled(hass):
        return {"enabled": False,
                "message": "What-if estimates are turned off (Settings → Household)."}

    # Fill any gaps in the structured args from the free-text phrasing.
    parsed = parse_setback(change)
    delta = _num(delta_degrees)
    if delta is None:
        delta = parsed.get("delta")
    win = _num(hours)
    if win is None:
        win = parsed.get("hours")
    if not direction or direction not in ("lower", "raise"):
        direction = parsed.get("direction", "lower")
    if delta is None:
        return {"error": "need_delta",
                "message": "How many degrees do you want to change it by?"}
    if win is None:
        win = 8.0  # a sensible default window (a night)

    tstat = thermostat(hass, _first_entity(_opt(hass, "whatif_indoor_entity", None)))
    if tstat is None:
        return {"error": "no_thermostat",
                "message": "I can't find a thermostat to reason about."}
    a = tstat.attributes or {}
    setpoint = _num(a.get("temperature"))
    if setpoint is None:
        setpoint = _num(a.get("target_temp_high")) or _num(a.get("current_temperature"))
    if setpoint is None:
        return {"error": "no_setpoint",
                "message": "That thermostat isn't reporting a target temperature."}
    unit = a.get("temperature_unit")
    if not unit:
        try:
            unit = getattr(getattr(hass.config, "units", None), "temperature_unit", "°")
        except Exception:
            unit = "°"

    src = outdoor_source(hass, _first_entity(_opt(hass, "whatif_outdoor_entity", None)))
    if not src:
        return {"error": "no_outdoor",
                "message": "I don't have an outdoor temperature source to compare "
                           "against. Point me at one in Settings → Household."}
    out_eid, out_attr = src
    reader = read or read_series
    series = await reader(hass, out_eid, _LOOKBACK_HOURS, attr=out_attr)

    res = estimate_setback(
        outdoor_series=series, setpoint=setpoint, delta=delta, window_hours=win,
        direction=direction, min_history_hours=min_hours(hass), unit=unit or "°")
    res["thermostat"] = getattr(tstat, "entity_id", None)
    res["thermostat_name"] = a.get("friendly_name") or getattr(tstat, "entity_id", None)
    res["setpoint"] = _round(setpoint)
    res["outdoor_entity"] = out_eid
    _attach_setback_backtest(res, outdoor_series=series, setpoint=setpoint,
                             delta=delta, window_hours=win, direction=direction)
    return res


def _attach_setback_backtest(res: dict, *, outdoor_series, setpoint, delta,
                             window_hours, direction) -> None:
    """Run the replay back-test and fold its error bound into an enough-data result:
    a `backtest` block, a widened `backtested_low/high_pct` band, a typed claim, and
    a note on the message. Additive — the model band (low_pct/high_pct) is left as is."""
    if not res.get("enough_data"):
        return
    bt = backtest_setback(outdoor_series=outdoor_series, setpoint=setpoint,
                          delta=delta, window_hours=window_hours, direction=direction)
    res["backtest"] = bt
    e = res.get("energy")
    if not (bt.get("backtested") and isinstance(e, dict) and "low_pct" in e):
        return
    band = bt["band_pct"]
    e["backtested_low_pct"] = max(0, int(e["low_pct"]) - band)
    e["backtested_high_pct"] = min(100, int(e["high_pct"]) + band)
    bias = bt["bias_pct"]
    bias_note = ("" if abs(bias) < 2 else
                 (", and tends to read about %d%% %s"
                  % (abs(bias), "high" if bias > 0 else "low")))
    res.setdefault("claims", []).append(_finding(
        "Back-tested against your last %d comparable windows, the estimate landed "
        "within about %d points of what the outdoor temperatures actually "
        "supported%s; I've widened the range to %d–%d%% to cover that."
        % (bt["windows"], band, bias_note,
           e["backtested_low_pct"], e["backtested_high_pct"]),
        "observation", 0.7, bt["windows"]))
    res["message"] = res.get("message", "") + (
        " Back-tested on your last %d windows, expect about %d–%d%%."
        % (bt["windows"], e["backtested_low_pct"], e["backtested_high_pct"]))


# ── load-shift ("run X at 2am instead") ──────────────────────────────────────

def _appliance_watts(hass, appliance: str) -> tuple:
    """Resolve an appliance to (watts, display_name). Tries an entity id with a
    numeric power reading, then the energy `appliances` profile by name. Returns
    (None, name) when the draw can't be determined."""
    name = str(appliance or "").strip()
    # An explicit power/switch entity whose state is a wattage.
    if "." in name and hass is not None:
        st = hass.states.get(name)
        if st is not None:
            w = _num(getattr(st, "state", None))
            if w is not None:
                unit = str((st.attributes or {}).get("unit_of_measurement", "")).lower()
                if unit == "kw":
                    w *= 1000.0
                disp = (st.attributes or {}).get("friendly_name") or name
                return (w, disp)
    # The owner's appliance profile (name/entity match → configured or live watts).
    try:
        from . import energy
        profile = energy._cfg("appliances", []) or []
    except Exception:
        profile = []
    low = name.lower()
    for ap in profile if isinstance(profile, list) else []:
        if not isinstance(ap, dict):
            continue
        an = str(ap.get("name", "") or "")
        ae = str(ap.get("entity", "") or "")
        if low and (low in an.lower() or low == ae.lower()):
            w = _num(ap.get("watts"))
            if w is None and ae and hass is not None:
                st = hass.states.get(ae)
                if st is not None:
                    w = _num(getattr(st, "state", None))
                    if w is not None and str((st.attributes or {}).get(
                            "unit_of_measurement", "")).lower() == "kw":
                        w *= 1000.0
            return (w, an or ae or name)
    return (None, name or "that appliance")


def _bucket_hourly(series: list, tz=None) -> tuple:
    """Bucket a (ts, watts) series by local hour-of-day. Returns (hourly, span_h,
    samples) where hourly maps hour → {mean, n, lo, hi}."""
    from datetime import datetime, timezone
    buckets: dict = {}
    for ts, val in series or []:
        if val is None:
            continue
        try:
            dt = datetime.fromtimestamp(ts, tz or timezone.utc)
            h = dt.hour
        except Exception:
            continue
        b = buckets.setdefault(h, {"sum": 0.0, "n": 0, "lo": val, "hi": val})
        b["sum"] += val
        b["n"] += 1
        b["lo"] = min(b["lo"], val)
        b["hi"] = max(b["hi"], val)
    hourly = {h: {"mean": b["sum"] / b["n"], "n": b["n"], "lo": b["lo"], "hi": b["hi"]}
              for h, b in buckets.items() if b["n"] > 0}
    if series:
        span_h = (series[-1][0] - series[0][0]) / 3600.0
    else:
        span_h = 0.0
    return hourly, span_h, len(series or [])


def _bucket_by_day_hour(series: list, tz=None) -> dict:
    """Bucket a (ts, watts) series into {day_key: {hour: mean_watts}} by local day
    and hour, for the leave-one-day-out back-test."""
    from datetime import datetime, timezone
    raw: dict = {}  # day_key -> hour -> [sum, n]
    for ts, val in series or []:
        v = _num(val)
        if v is None:
            continue
        try:
            dt = datetime.fromtimestamp(ts, tz or timezone.utc)
        except Exception:
            continue
        day = (dt.year, dt.month, dt.day)
        hh = raw.setdefault(day, {})
        s = hh.setdefault(dt.hour, [0.0, 0])
        s[0] += v
        s[1] += 1
    return {day: {h: (s[0] / s[1]) for h, s in hh.items() if s[1] > 0}
            for day, hh in raw.items()}


async def estimate_shift(hass, *, appliance: str = "", from_time=None, to_time=None,
                         now: Optional[float] = None, read=None, meter=None,
                         peak=None, appliance_power=None) -> dict:
    """Estimate moving an appliance's run to a different hour, from the whole-home
    meter's recorded history (peak-overlap framing). Read-only — only estimates and
    offers; never schedules. Seams (meter/peak/appliance_power/read) are injectable
    for tests. Never raises."""
    if not whatif_enabled(hass):
        return {"enabled": False,
                "message": "What-if estimates are turned off (Settings → Household)."}
    if not appliance:
        return {"error": "need_appliance",
                "message": "Which appliance do you want to move?"}

    aw = _num(appliance_power)
    disp = appliance
    if aw is None:
        aw, disp = _appliance_watts(hass, appliance)
    if aw is None or aw <= 0:
        return {"error": "need_appliance_power", "appliance": disp,
                "message": "I don't know how much power %s draws. Point me at its "
                           "power sensor, or add it in Settings → Energy." % disp}

    # The whole-home meter (explicit seam, else energy's discovery).
    meter_eid = meter
    if not meter_eid:
        try:
            from . import energy
            _val, meter_eid = energy._read_whole_home_watts(hass)
        except Exception:
            meter_eid = None
    if not meter_eid:
        return {"error": "no_meter",
                "message": "I don't have a whole-home power meter to compare times. "
                           "Pick one in Settings → Energy."}

    pk = _num(peak)
    if pk is None:
        try:
            from . import energy
            pk = _num(energy._peak_threshold())
        except Exception:
            pk = None

    reader = read or read_series
    series = await reader(hass, meter_eid, _LOOKBACK_HOURS, attr=None)

    tz = None
    try:
        from homeassistant.util import dt as dt_util
        tz = dt_util.get_time_zone(getattr(hass.config, "time_zone", None) or "UTC")
    except Exception:
        tz = None
    hourly, span_h, samples = _bucket_hourly(series, tz)

    fh = parse_hour(from_time)
    if fh is None:
        # default "from" = the current hour
        from datetime import datetime, timezone
        try:
            fh = datetime.fromtimestamp(now if now is not None else time.time(),
                                        tz or timezone.utc).hour
        except Exception:
            fh = 18
    th = parse_hour(to_time)
    if th is None:
        return {"error": "need_to_time",
                "message": "What time do you want to move %s to?" % disp}

    res = estimate_load_shift(
        hourly=hourly, appliance_watts=aw, from_hour=fh, to_hour=th, peak_watts=pk,
        total_span_hours=span_h, total_samples=samples,
        min_history_hours=min_hours(hass), appliance_name=disp)
    res["meter_entity"] = meter_eid
    _attach_shift_backtest(res, series=series, tz=tz, from_hour=fh, to_hour=th)
    return res


def _attach_shift_backtest(res: dict, *, series, tz, from_hour, to_hour) -> None:
    """Fold the leave-one-day-out back-test into an enough-data load-shift result:
    a `backtest` block, a widened `draw_drop_w.backtested_low/high`, a typed claim,
    and a note on the message. Additive — the spread-based range is left as is."""
    if not res.get("enough_data"):
        return
    bt = backtest_load_shift(daily=_bucket_by_day_hour(series, tz),
                             from_hour=from_hour, to_hour=to_hour)
    res["backtest"] = bt
    e = res.get("energy")
    dd = e.get("draw_drop_w") if isinstance(e, dict) else None
    if not (bt.get("backtested") and isinstance(dd, dict)):
        return
    band = bt["band_w"]
    dd["backtested_low"] = int(round(dd.get("low", 0) - band))
    dd["backtested_high"] = int(round(dd.get("high", 0) + band))
    res.setdefault("claims", []).append(_finding(
        "Back-tested leave-one-day-out across %d recorded days, the drop estimate "
        "was within about %dW of each day's actual; allowing for that, expect "
        "roughly %d–%dW." % (bt["days"], band, max(0, dd["backtested_low"]),
                             max(0, dd["backtested_high"])),
        "observation", 0.7, bt["days"]))
    res["message"] = res.get("message", "") + (
        " Back-tested over %d days, expect about %d–%dW less."
        % (bt["days"], max(0, dd["backtested_low"]), max(0, dd["backtested_high"])))
