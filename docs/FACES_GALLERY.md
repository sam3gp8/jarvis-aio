# Faces Tab — Per-Person Training-Photo Gallery (#922)

> **Enhancement #922** (Faces tab modernization), slices 1–5 in one PR. The
> earlier two-zone card layout (#920, merged before #922 was opened) was
> pre-issue groundwork, not a numbered slice — so this PR starts the #922
> slice count at 1. (No "1a": that numbering already belongs to the unrelated
> boundary advisory 1a/1b.)

## What it does

Clicking a resident's or known guest's card image (when they have enrolled
photos) opens a **training-photo gallery modal** instead of the single-photo
lightbox: every stored photo for that person, newest first, with a large
viewer, per-photo actions, and a collection switcher in the header.

* **Viewer** — large image, Prev/Next, provenance badges (AUTO/MANUAL ·
  DAY/NIGHT · camera · timestamp), a `NEWEST` marker on the newest photo.
* **Per-photo actions** — delete just this photo, or **reclassify** it onto
  another person (the per-frame false-match fix, Frigate-style). The photo
  keeps its manual/auto nature when it moves.
* **Header** — switch collections (residents + guests, with photo counts),
  rename a person (photos **and** the resident/guest entry move together),
  delete all photos, close. `📷 Add photo` uploads another training photo.
* **Grid** — every photo as a thumbnail; clicking one selects it in the viewer.
* **Card fallback** — a resident card with no fresh sighting now shows their
  **newest enrolled photo** (the last recognized face) instead of an arbitrary
  stored one.
* **Cards are photo + name only** (slice 5) — the stats line that used to
  sit under the name (age, camera, confidence, source, photo count) was
  truncated and duplicated the modal. It now lives in the modal as a
  `Last sighting · camera · confidence · age · source` info line; the
  header count and training-progress line cover the rest. Recently-Seen
  cards keep their stats line — it is the decision input for labelling.

Cards with no enrolled photos keep the existing enlarge lightbox.

## Where the photos live (unchanged storage)

Enrolled photos are private files under `<config>/jarvis/faces_ref`:

* primary slot: `<norm>.jpg` (+ optional `<norm>.auto` marker for auto-enrolled)
* gallery: `<norm>/<source>-<ts>-<bucket>-<cam>.jpg` (`source` = `auto` |
  `manual`, `bucket` = `day` | `night`)

Nothing is served from `www` / unauthenticated URLs. The gallery is read
inline over authenticated websockets, same bar as `jarvis/face_reference`.

## Backend API (`recognition.py`)

* `list_gallery_frames(name)` — all photos newest first; the newest is
  flagged `is_latest`.
* `latest_gallery_frame(s)` — newest photo only (card fallback).
* `delete_gallery_frame(name, frame_id)` — delete exactly one photo.
* `move_gallery_frame(from, to, frame_id)` — move one photo into another
  person's gallery, preserving manual/auto nature.
* `rename_person_photos(old, new)` — move primary + gallery + auto marker.
* `_resolve_gallery_frame_path(name, frame_id)` — the single choke point for
  caller-supplied ids: the `__primary__` sentinel maps to the single-file
  slot; any other id must be a bare gallery filename (no separators, parses
  as a gallery frame) inside the person's own directory. Traversal-safe by
  construction.

## WebSocket commands (`websocket.py`, all `@require_admin`)

* `jarvis/face_gallery_frame` — `{name, frame_id}` → one photo as a data URL.
* `jarvis/face_gallery` — actions: `list` (frames for a person), `delete`,
  `move` (target must be a resident or known guest), `rename` (target must
  be free — rename never merges two people).
* `jarvis/faces` `list` now also returns `latest_frames`.

## Deliberately not ported

Frigate's "Neueste Erkennungen" stream is not replicated: JARVIS stores only
the latest recognition per camera, and the gallery is the source of truth for
training photos. There is also no unclassified-photo pool — JARVIS enrolls
labelled photos directly.

## Tests

`tests/unit/test_recognition_gallery.py` (9 tests: ordering/newest flag, single
delete, traversal rejection, move preserving nature, rename incl. marker and
timestamp-collision bumping) plus the existing faces/WS-contract suites.
