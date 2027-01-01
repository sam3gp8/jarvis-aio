"""One-command backup / restore of JARVIS state — memory, patterns, knowledge,
and config — so a device re-flash or migration doesn't lose it.

Everything JARVIS persists normally lives under the HA config dir. ``create_backup``
tars it into ``/config/jarvis_backups/`` (download that file before re-flashing);
``restore_backup`` extracts it back into place. Both are plain, off-loop file I/O
so callers run them via ``hass.async_add_executor_job``.

External DB storage (issue #491c): an operator can relocate JARVIS's ``.db`` files
to a separate volume/share via ``db_storage_path``. Those live DBs are then NOT
under ``<config>/jarvis`` any more, so a naive archive of the config dir would both
miss them *and* ship stale pre-relocation copies. Backup therefore also captures the
external DBs (stored in the archive under the normal ``jarvis/`` layout, so a restore
onto a default install just works), and restore relocates the restored DBs back onto
the external volume when one is configured.
"""
from __future__ import annotations

import glob
import os
import tarfile
import time

# Everything JARVIS persists, relative to the HA config dir (/config).
_STATE_PATHS = [
    "jarvis",              # DBs (knowledge/patterns/conversations/reminders), config.json, docs, json state
    "jarvis.db",           # fts5 keyword-memory fallback
    "jarvis_memory",       # ChromaDB semantic memory
    "jarvis_persona.txt",
    "jarvis_routines.yaml",
]
_BACKUP_SUBDIR = "jarvis_backups"


def _is_db_file(name: str) -> bool:
    """A SQLite database file or one of its sidecars (-wal/-shm/-journal).

    Mirrors the redirect rule in ``paths.config_path`` (only ``jarvis/*.db`` is
    relocated to external storage); the sidecars SQLite creates next to the db
    are matched too so a backup/restore moves them together."""
    return name.endswith(".db") or ".db-" in name


def _external_storage_dir(storage_dir):
    """Resolve the active external DB storage dir (issue #491c) to a string path,
    or None when the default ``<config>/jarvis`` location is in use.

    ``storage_dir`` lets a caller (and the tests) inject the path explicitly; when
    it is None we auto-detect from ``paths.jarvis_storage_dir()``. The import is
    done lazily and defensively so this module keeps loading in isolation (the
    unit harness loads ``backup.py`` with no package parent)."""
    if storage_dir:
        return str(storage_dir)
    paths = None
    try:
        from . import paths  # normal package load
    except Exception:
        try:
            import custom_components.jarvis.paths as paths  # type: ignore
        except Exception:
            return None
    try:
        d = paths.jarvis_storage_dir()
        return str(d) if d else None
    except Exception:
        return None


def create_backup(config_dir: str, storage_dir=None) -> str:
    """Archive all JARVIS state into a timestamped tar.gz. Returns its path.

    When external DB storage is active, the live ``.db`` files (which live outside
    ``<config>/jarvis``) are captured too, under the archive's ``jarvis/`` layout,
    and the stale in-config copies are skipped so the backup never ships them."""
    ext = _external_storage_dir(storage_dir)
    bdir = os.path.join(config_dir, _BACKUP_SUBDIR)
    os.makedirs(bdir, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(bdir, f"jarvis-state-{stamp}.tar.gz")

    def _skip_stale_db(tarinfo):
        # DBs live on the external volume now — don't ship the stale <config>/jarvis
        # copies; the live ones are added from `ext` below.
        if ext is not None and _is_db_file(os.path.basename(tarinfo.name)):
            return None
        return tarinfo

    with tarfile.open(path, "w:gz") as tar:
        for rel in _STATE_PATHS:
            full = os.path.join(config_dir, rel)
            if os.path.exists(full):
                tar.add(full, arcname=rel,
                        filter=_skip_stale_db if rel == "jarvis" else None)
        # Live external DBs: store them under the normal `jarvis/` layout so a
        # restore onto a default install lands them where the code reads them, and
        # a restore onto an external-storage install relocates them (see below).
        if ext is not None and os.path.isdir(ext):
            for root, _dirs, files in os.walk(ext):
                for fn in files:
                    fpath = os.path.join(root, fn)
                    arcname = os.path.join("jarvis", os.path.relpath(fpath, ext))
                    tar.add(fpath, arcname=arcname)
    return path


def restore_backup(config_dir: str, archive: str = "", storage_dir=None) -> str:
    """Restore JARVIS state from a backup archive (the latest if none named).
    Returns the archive path used. Restart HA afterwards to load it.

    When external DB storage is active, the restored ``.db`` files are moved from
    ``<config>/jarvis`` onto the external volume so the live system finds them."""
    ext = _external_storage_dir(storage_dir)
    bdir = os.path.join(config_dir, _BACKUP_SUBDIR)
    if not archive:
        cands = sorted(glob.glob(os.path.join(bdir, "jarvis-state-*.tar.gz")))
        if not cands:
            raise FileNotFoundError(f"no JARVIS backups found in {bdir}")
        archive = cands[-1]
    elif not os.path.isabs(archive):
        archive = os.path.join(bdir, archive)
    if not os.path.exists(archive):
        raise FileNotFoundError(archive)
    with tarfile.open(archive, "r:gz") as tar:
        try:
            tar.extractall(config_dir, filter="data")   # py3.12+ safe extraction
        except TypeError:
            # Fallback only on Python < 3.12 (no `filter` kwarg); this integration
            # targets py3.13+, so the safe path above is what actually runs. The
            # archive is a JARVIS-created local state backup, not external input.
            tar.extractall(config_dir)                   # nosec B202
    if ext is not None:
        _relocate_dbs_to_external(config_dir, ext)
    return archive


def _relocate_dbs_to_external(config_dir: str, ext: str) -> None:
    """Move restored ``jarvis/*.db`` (and sidecars) onto the external volume,
    preserving the sub-path, via a cross-device-safe move. Non-db files (config.json,
    docs, …) stay in ``<config>/jarvis`` — only the DBs are relocated, matching
    ``paths.config_path``'s redirect rule."""
    src_root = os.path.join(config_dir, "jarvis")
    if not os.path.isdir(src_root):
        return
    try:
        from . import paths  # for safe_move_file (cross-device EXDEV fallback)
    except Exception:
        try:
            import custom_components.jarvis.paths as paths  # type: ignore
        except Exception:
            paths = None
    for root, _dirs, files in os.walk(src_root):
        for fn in files:
            if not _is_db_file(fn):
                continue
            src = os.path.join(root, fn)
            rel = os.path.relpath(src, src_root)
            dst = os.path.join(ext, rel)
            os.makedirs(os.path.dirname(dst) or ext, exist_ok=True)
            if paths is not None and hasattr(paths, "safe_move_file"):
                paths.safe_move_file(src, dst)
            else:
                os.replace(src, dst)
