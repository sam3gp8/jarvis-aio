"""
JARVIS — best-effort resident recognition via the local vision LLM (#140 Phase 3).

For households with NO dedicated face backend (Frigate/DoubleTake/CompreFace),
only JARVIS's own vision model, this asks that model whether the person on a
camera frame matches an enrolled resident reference photo.

It is a **guess**, not a recognition. LLM face-matching is unreliable for
identity, so the result is written only to ``recognition._LLM_GUESS_CACHE`` (via
``remember_llm_guess``) which the intrusion stand-down (`resident_present`)
never reads — a mis-guess can never disable an alert. It feeds only the Faces
panel, flagged low-confidence.

Opt-in: the ``llm_face_recognition`` config flag (default off). Best-effort
throughout — any failure returns None and never disturbs the vision pipeline
that triggered it.
"""
from __future__ import annotations

import functools
import json
import logging
import re
import time as _time
from typing import Optional

_LOGGER = logging.getLogger(__name__)

# The matcher always sends two images: one sheet holding everyone's reference
# photos, and the current frame. Sending each photo separately grew with the
# household and with training, and vision models limit images per request.
_MAX_PEOPLE = 12
_SHEET_COLS = 5          # photos per person
_SHEET_CELL = 240        # px per photo
_FAILURE_LOG_EVERY = 1800.0
_last_failure_log = 0.0

# Shadow calibration: at most one comparison per resident per this interval, so a
# busy camera doesn't spend vision tokens on the same person over and over (§7B).
# Lowered 15→5 min (v9.329.0) so the training panel accrues samples in a usable
# time instead of taking days to reach the graduation floor (#140 Phase 3).
_SHADOW_CAL_THROTTLE = 300.0   # 5 min
_last_shadow_cal: dict[str, float] = {}


class MatchError(Exception):
    """The comparison couldn't be made. That isn't the same as "not recognised"."""


def _enabled() -> bool:
    try:
        from . import jarvis_config
        return bool(jarvis_config.get("llm_face_recognition", False))
    except Exception:
        return False


def _chat(client, **kwargs):
    """Call ``client.chat`` with ``thinking=False`` to suppress hidden reasoning
    tokens on models that honour it (e.g. gemma4:26b), falling back for minimal
    stub clients / signatures that don't accept the kwarg (#41 §7A)."""
    try:
        return client.chat(thinking=False, **kwargs)
    except TypeError:
        return client.chat(**kwargs)


def _parse_result(raw: str, allowed: dict) -> Optional[dict]:
    """Extract {name, confidence} from the model reply. ``allowed`` maps
    lowercased resident name → display name. Returns a dict only when the model
    named one of the enrolled residents (not 'unknown'). Never raises."""
    try:
        s = (raw or "").strip()
        if s.startswith("```"):
            s = re.sub(r"^```[a-zA-Z]*\n?", "", s).rstrip("`").strip()
        data = None
        try:
            data = json.loads(s)
        except Exception:
            m = re.search(r"\{.*\}", s, re.DOTALL)
            if m:
                data = json.loads(m.group(0))
        if not isinstance(data, dict):
            return None
        name = str(data.get("name") or "").strip()
        if not name or name.lower() in ("unknown", "none", "null", ""):
            return None
        display = allowed.get(name.lower())
        if not display:
            return None  # model named someone who isn't an enrolled resident
        try:
            conf = float(data.get("confidence", 0) or 0)
        except (TypeError, ValueError):
            conf = 0.0
        conf = max(0.0, min(100.0, conf))
        return {"name": display, "confidence": round(conf, 1)}
    except Exception:
        return None


def _known_people() -> list[str]:
    """Residents, then known guests. Guests matter too: without their photos a
    regular visitor can only be mistaken for whoever they look most like."""
    from . import face_roster, guest_roster
    out = list(face_roster.residents())
    seen = {n.lower() for n in out}
    for g in guest_roster.guests():
        # A guest entry that is really a resident's alias shares their photos.
        key = (face_roster.canonical_name(g["name"]) or g["name"]).lower()
        if key not in seen:
            seen.add(key)
            out.append(g["name"])
    return out


def _reference_sheet(people: list) -> tuple:
    """(JPEG bytes, names shown): one labelled row of photos per person. ``people``
    is [(name, [path, …]), …]. Photos that can't be opened are left out; someone
    with none left isn't shown. (None, []) when nothing is usable."""
    import io
    from PIL import Image, ImageDraw, ImageOps
    rows = []
    for name, paths in people:
        cells = []
        for path in paths[:_SHEET_COLS]:
            try:
                with Image.open(path) as im:
                    # Phones store portraits sideways with a rotation tag.
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    cells.append(ImageOps.contain(im, (_SHEET_CELL, _SHEET_CELL)))
            except Exception:
                _LOGGER.debug("unreadable reference photo for %s: %s", name, path)
        if cells:
            rows.append((name, cells))
    if not rows:
        return None, []
    label_h, pad = 26, 6
    row_h = _SHEET_CELL + label_h + pad
    width = max(len(c) for _, c in rows) * (_SHEET_CELL + pad) + pad
    sheet = Image.new("RGB", (width, row_h * len(rows) + pad), (24, 24, 28))
    draw = ImageDraw.Draw(sheet)
    for r, (_name, cells) in enumerate(rows):
        y = pad + r * row_h
        # Numbers only: the built-in font can't draw every name, so the prompt
        # says whose row is whose.
        draw.text((pad, y), f"Row {r + 1}", fill=(255, 255, 255), font_size=20)
        for c, im in enumerate(cells):
            sheet.paste(im, (pad + c * (_SHEET_CELL + pad), y + label_h))
    out = io.BytesIO()
    sheet.save(out, format="JPEG", quality=88)
    return out.getvalue(), [name for name, _ in rows]


def reference_photos(prefer_night: Optional[bool] = None) -> dict:
    """``{name: [photo path, …]}`` for everyone the matcher knows who has photos.
    Executor only (file I/O)."""
    from . import recognition
    out = {}
    for name in _known_people():
        paths = recognition.face_reference_paths(
            name, prefer_night=prefer_night, limit=_SHEET_COLS)
        if paths:
            out[name] = paths
    return out


def _match_sync(client, model: str, image_b64: str, *,
                prefer_night: Optional[bool] = None,
                photos: Optional[dict] = None) -> Optional[dict]:
    """Compare a frame with everyone's reference photos, or just ``photos`` when
    given. Returns {name, confidence}, or None when the model doesn't recognise
    anyone or nobody has photos. Raises :class:`MatchError` when the comparison
    itself failed. Runs on the executor."""
    import base64
    people = list((reference_photos(prefer_night) if photos is None else photos).items())
    if not people:
        return None
    try:
        sheet, shown = _reference_sheet(people[:_MAX_PEOPLE])
    except Exception as exc:
        raise MatchError(f"couldn't prepare the reference photos: {exc}") from exc
    if not sheet:
        raise MatchError("none of the stored reference photos could be opened")

    listing = "; ".join(f"row {i + 1} = {n}" for i, n in enumerate(shown))
    names = " | ".join(shown)
    content = [
        {"type": "text", "text": (
            "Image 1 is a sheet of reference photos of people this household knows, "
            f"one person per row: {listing}. Every photo in a row is the same person, "
            "in different light and from different cameras.")},
        {"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(sheet).decode()}},
        {"type": "text", "text": "Image 2 is the current camera frame:"},
        {"type": "image_url",
         "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
        {"type": "text", "text": (
            "Is the person in image 2 one of them? Compare the face with every row: "
            "face shape, hairline, eyes, nose, facial hair, glasses. Clothing, "
            "background and lighting are not evidence. If two rows fit about equally "
            'well, or the face can\'t be seen clearly, answer "unknown". Reply with '
            f'ONLY JSON: {{"name": "<{names} | unknown>", '
            '"confidence": <integer 0-100>}')},
    ]
    try:
        result = _chat(
            client,
            messages=[
                {"role": "system",
                 "content": "Respond with JSON only. Be conservative; prefer 'unknown'."},
                {"role": "user", "content": content},
            ],
            max_tokens=300,
            temperature=0.0,
            model_override=model or None,
        )
    except Exception as exc:
        raise MatchError(f"{type(exc).__name__}: {str(exc)[:200]}") from exc
    text = (result or {}).get("text") or ""
    if not text.strip():
        raise MatchError("the vision model returned an empty reply")
    return _parse_result(text, {n.lower(): n for n in shown})


def _note_failure(model: str, exc: Exception) -> None:
    """Say so when matching can't run, at most twice an hour. It used to fail
    silently, which looks the same as never recognising anyone."""
    global _last_failure_log
    now = _time.time()
    if now - _last_failure_log < _FAILURE_LOG_EVERY:
        return
    _last_failure_log = now
    _LOGGER.warning("JARVIS: best-effort face matching failed (%s): %s", model, exc)
    try:
        from .websocket import jarvis_log
        jarvis_log("CAMERA", f"face matching failed ({model}): {exc}")
    except Exception:
        pass


async def identify(hass, image_b64: str, camera_entity: str, *,
                   prefer_night: Optional[bool] = None,
                   photos: Optional[dict] = None,
                   strict: bool = False) -> Optional[dict]:
    """Best-effort: is the person in ``image_b64`` someone with reference photos?
    Returns {name, confidence} or None. Opt-in. ``prefer_night`` selects
    lighting-matched references; when unset it's derived from the sun. ``photos``
    replaces the stored photos with an explicit set. Never raises,
    unless ``strict`` asks for :class:`MatchError` when no comparison was made."""
    if not image_b64 or not _enabled():
        return None
    model = ""
    try:
        from . import camera, jarvis_config, recognition
        if prefer_night is None:
            try:
                prefer_night = recognition._lighting_bucket(hass) == "night"
            except Exception:
                prefer_night = None
        provider = jarvis_config.get("vision_provider", "groq") or "groq"
        model = jarvis_config.get("vision_model", camera.VISION_MODEL) or camera.VISION_MODEL
        client = await camera.async_make_client(hass, provider, model, None)
        if client is None:
            raise MatchError(f"no client for vision provider '{provider}'")
        return await hass.async_add_executor_job(
            functools.partial(_match_sync, client, model, image_b64,
                              prefer_night=prefer_night, photos=photos))
    except Exception as exc:
        _note_failure(model, exc)
        if strict:
            raise MatchError(str(exc)) from exc
        return None


def _tier1_has_fresh_match(hass, camera_entity: str) -> bool:
    """True when Frigate/DoubleTake already has a fresh (≤60s), confident, named
    match on this camera — so the LLM matcher can stand down and waste no vision
    tokens (Tier 1 always leads, #41 §7A). Best-effort; never raises."""
    try:
        from . import recognition
        last = recognition.last_seen_at(hass, camera_entity)
        if not last:
            return False
        name = last.get("name", "")
        conf = float(last.get("confidence", 0) or 0)
        age = last.get("age_seconds", 999)
        return bool(name and not recognition._is_unknown(name)
                    and conf >= recognition.CONFIDENCE_THRESHOLD
                    and age is not None and age <= 60)
    except Exception:
        return False


# Older than this, Frigate's last event may not be the person in this frame.
_CROP_MAX_AGE = 30.0


async def _best_face_frame(hass, camera_entity: str, image_b64: str) -> str:
    """Frigate's crop of the person if it saw one just now, else the frame given.
    In a whole-room shot a face is a few pixels wide, too small to compare."""
    try:
        import base64
        from datetime import datetime, timezone
        from .camera import _EVENT_CACHE, _downscale_jpeg, _fetch_frigate_image
        event = _EVENT_CACHE.get(camera_entity) or {}
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if (event.get("label") != "person"
                or (now - event["ts"]).total_seconds() > _CROP_MAX_AGE):
            return image_b64
        crop = await _fetch_frigate_image(hass, camera_entity, crop=True)
        if crop:
            small = await hass.async_add_executor_job(_downscale_jpeg, crop, 1024)
            return base64.b64encode(small).decode()
    except Exception:
        pass
    return image_b64


async def identify_and_store(hass, image_b64: str, camera_entity: str) -> Optional[dict]:
    """Run :func:`identify` and, on a match, record it as a low-confidence LLM
    guess (separate cache; never feeds intrusion). Returns the match or None.
    Short-circuits with no vision call when Tier 1 already named this camera."""
    if not _enabled() or _tier1_has_fresh_match(hass, camera_entity):
        return None
    from datetime import datetime, timezone
    seen_at = datetime.now(timezone.utc).replace(tzinfo=None)
    image_b64 = await _best_face_frame(hass, camera_entity, image_b64)
    match = await identify(hass, image_b64, camera_entity)
    if not match:
        return None
    try:
        import base64
        from . import recognition
        cam = (camera_entity or "").split(".", 1)[-1]
        newer = recognition._LLM_GUESS_CACHE.get(camera_entity)
        if newer and newer["ts"] > seen_at:
            return match   # a quicker reply about a later frame is already in
        key = await recognition.store_guess_snapshot(
            hass, camera_entity, base64.b64decode(image_b64))
        recognition.remember_llm_guess(cam, match["name"], match["confidence"],
                                       snapshot_key=key, seen_at=seen_at)
        _LOGGER.info("JARVIS: best-effort LLM face guess — %s on %s (~%.0f%%)",
                     match["name"], camera_entity, match["confidence"])
    except Exception:
        pass
    return match


async def shadow_calibrate(hass, camera_entity: str, expected_name: str,
                           backend_conf: float, image_bytes: bytes) -> None:
    """Fire-and-forget shadow comparison (#41 §7B): run the LLM matcher on a frame
    that a backend already named confidently, and record whether it agreed, so the
    matcher's accuracy is measured without ever affecting the trusted cache or
    intrusion. Gated on ``llm_face_recognition``, ``backend_conf >= 85`` and
    ``expected_name`` being a resident; throttled to at most once per resident per
    ``_SHADOW_CAL_THROTTLE``.

    Measurement is NO LONGER gated on ``llm_face_autotrain`` (v9.329.0): that
    switch only governs auto-ENROLLMENT of reference files, so coupling the
    accuracy measurement to it left most setups recording zero samples and the
    training panel frozen (#140 Phase 3). Recording outcomes is read-only telemetry
    — it never writes a reference and never touches the trusted cache. Never
    raises."""
    try:
        if not image_bytes or not _enabled():
            return
        from . import face_roster, recognition
        if float(backend_conf or 0.0) < 85.0 or not face_roster.is_resident(expected_name):
            return
        canon = face_roster.canonical_name(expected_name) or expected_name
        gkey = canon.strip().lower()
        now = _time.time()
        if now - _last_shadow_cal.get(gkey, 0.0) < _SHADOW_CAL_THROTTLE:
            return
        _last_shadow_cal[gkey] = now

        import base64
        b64 = base64.b64encode(image_bytes).decode()
        if not await hass.async_add_executor_job(
                recognition.reference_count, canon):
            return   # no photos of them yet, so there's nothing to test
        try:
            match = await identify(hass, b64, camera_entity, strict=True)
        except MatchError:
            _last_shadow_cal.pop(gkey, None)
            return   # a failed request says nothing about accuracy
        if match is None:
            outcome, llm_conf = "abstained", 0.0
        else:
            same = (face_roster.canonical_name(match.get("name", "")).strip().lower()
                    == canon.strip().lower())
            outcome = "agreed" if same else "wrong_person"
            llm_conf = float(match.get("confidence", 0.0) or 0.0)
        await hass.async_add_executor_job(
            functools.partial(recognition.record_llm_calibration, expected_name,
                              outcome, backend_conf=float(backend_conf or 0.0),
                              llm_conf=llm_conf, source="shadow"))
        _LOGGER.debug("JARVIS: shadow calibration for %s → %s (~%.0f%%)",
                      expected_name, outcome, llm_conf)
    except Exception:
        pass


async def calibrate_enrollment(hass, name: str, probe_b64: str,
                               paths_by_name: dict) -> None:
    """Backend-free training sample (#140 Phase 3): score a just-enrolled resident
    photo against that resident's OTHER references, with the other residents present
    as distractors, and record the outcome — so the training panel progresses from
    the user's own enrollments with no face backend at all.

    This closes the chicken-and-egg gap where the only accuracy samples came from a
    backend already naming the person. ``paths_by_name`` MUST be a snapshot taken
    BEFORE the new frame was stored, so the probe itself is held OUT of the
    comparison set (otherwise an upload would trivially 'agree' with itself and
    inflate accuracy — the matcher would graduate without being any good on real
    frames). The enrolling resident must already have ≥1 other reference.

    Opt-in (``llm_face_recognition``). Records only to the calibration window via
    ``record_llm_calibration`` — never the trusted cache, never intrusion. A single
    uploaded frame can't graduate a resident on its own: graduation still needs
    ≥3 references and ≥10 samples at ≥90% agreement, and a wrong-person correction
    from a real sighting demotes immediately. Never raises."""
    try:
        if not probe_b64 or not _enabled():
            return
        from . import face_roster, recognition
        canon = face_roster.canonical_name(name) or name
        if not face_roster.is_resident(canon):
            return
        # A genuine hold-out needs at least one OTHER reference of this resident in
        # the snapshot to compare the new frame against.
        own = paths_by_name.get(canon) or paths_by_name.get(name) or []
        if len(own) < 1:
            return
        # The person must be on the sheet even when there are more than fit.
        ordered = {canon: own, **{n: p for n, p in paths_by_name.items()
                                  if n not in (canon, name)}}
        try:
            match = await identify(hass, probe_b64, "", photos=ordered, strict=True)
        except MatchError:
            return   # a failed request says nothing about accuracy
        if match is None:
            outcome, llm_conf = "abstained", 0.0
        else:
            same = (face_roster.canonical_name(match.get("name", "")).strip().lower()
                    == canon.strip().lower())
            outcome = "agreed" if same else "wrong_person"
            llm_conf = float(match.get("confidence", 0.0) or 0.0)
        await hass.async_add_executor_job(
            functools.partial(recognition.record_llm_calibration, canon, outcome,
                              backend_conf=100.0, llm_conf=llm_conf, source="enroll"))
        _LOGGER.debug("JARVIS: enrollment calibration for %s → %s (~%.0f%%)",
                      canon, outcome, llm_conf)
    except Exception:
        pass
