"""Backup/restore of JARVIS state — archive, wipe, restore round-trip."""
import importlib.util
import os
from pathlib import Path

import pytest

COMP = Path(__file__).resolve().parents[2] / "custom_components" / "jarvis"


def _load_backup():
    spec = importlib.util.spec_from_file_location("jarvis_backup", COMP / "backup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


backup = _load_backup()


def test_backup_restore_roundtrip(tmp_path):
    cfg = str(tmp_path)
    os.makedirs(os.path.join(cfg, "jarvis"))
    with open(os.path.join(cfg, "jarvis", "knowledge.db"), "w") as file:
        file.write("KNOW")
    with open(os.path.join(cfg, "jarvis.db"), "w") as file:
        file.write("FTS")
    os.makedirs(os.path.join(cfg, "jarvis_memory"))
    with open(os.path.join(cfg, "jarvis_memory", "chroma.sqlite3"), "w") as file:
        file.write("CHROMA")

    arc = backup.create_backup(cfg)
    assert os.path.exists(arc) and arc.endswith(".tar.gz")

    # wipe, then restore the latest backup
    os.remove(os.path.join(cfg, "jarvis", "knowledge.db"))
    os.remove(os.path.join(cfg, "jarvis.db"))
    used = backup.restore_backup(cfg)
    assert used == arc
    with open(os.path.join(cfg, "jarvis", "knowledge.db")) as file:
        assert file.read() == "KNOW"
    with open(os.path.join(cfg, "jarvis.db")) as file:
        assert file.read() == "FTS"
    with open(os.path.join(cfg, "jarvis_memory", "chroma.sqlite3")) as file:
        assert file.read() == "CHROMA"


def test_restore_no_backup_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup.restore_backup(str(tmp_path))


def test_backup_restore_with_external_db_storage(tmp_path):
    """External DB storage (#491c): the live DBs live OUTSIDE <config>/jarvis, so
    they must still be archived and, on restore, relocated back onto the external
    volume — not missed, and not shadowed by a stale in-config copy. Regression for
    the deferred audit finding (backup omitted the databases under external storage)."""
    import shutil

    cfg = str(tmp_path / "config")
    ext = str(tmp_path / "ext_db")
    os.makedirs(os.path.join(cfg, "jarvis"))
    os.makedirs(ext)
    # Live DB on the external volume, plus a WAL sidecar.
    with open(os.path.join(ext, "knowledge.db"), "w") as f:
        f.write("LIVE")
    with open(os.path.join(ext, "knowledge.db-wal"), "w") as f:
        f.write("WAL")
    # A STALE pre-relocation copy left in <config>/jarvis — must NOT be shipped.
    with open(os.path.join(cfg, "jarvis", "knowledge.db"), "w") as f:
        f.write("STALE")
    # A non-db config file in <config>/jarvis — backed up and must stay in place.
    with open(os.path.join(cfg, "jarvis", "config.json"), "w") as f:
        f.write("CFG")

    arc = backup.create_backup(cfg, storage_dir=ext)

    # Wipe everything, then restore with the same external storage active.
    shutil.rmtree(os.path.join(cfg, "jarvis"))
    shutil.rmtree(ext)
    os.makedirs(ext)
    backup.restore_backup(cfg, arc, storage_dir=ext)

    # Live DB (+ sidecar) relocated back onto the external volume, with LIVE content
    # (the stale in-config copy never entered the archive).
    with open(os.path.join(ext, "knowledge.db")) as f:
        assert f.read() == "LIVE"
    assert os.path.exists(os.path.join(ext, "knowledge.db-wal"))
    # Non-db config file restored in place, NOT relocated to the external volume.
    with open(os.path.join(cfg, "jarvis", "config.json")) as f:
        assert f.read() == "CFG"
    assert not os.path.exists(os.path.join(cfg, "jarvis", "knowledge.db"))


def test_external_db_backup_restores_onto_default_install(tmp_path):
    """A backup taken with external storage must also restore correctly onto a plain
    install (no external storage): the DBs land in <config>/jarvis where the code
    reads them by default."""
    import shutil

    cfg_a = str(tmp_path / "a")
    ext = str(tmp_path / "ext")
    os.makedirs(os.path.join(cfg_a, "jarvis"))
    os.makedirs(ext)
    with open(os.path.join(ext, "patterns.db"), "w") as f:
        f.write("PAT")
    arc = backup.create_backup(cfg_a, storage_dir=ext)

    cfg_b = str(tmp_path / "b")
    os.makedirs(os.path.join(cfg_b, "jarvis_backups"))
    shutil.copy(arc, os.path.join(cfg_b, "jarvis_backups", os.path.basename(arc)))
    # No storage_dir → default install: DB should land in <config>/jarvis.
    backup.restore_backup(cfg_b, os.path.basename(arc), storage_dir=None)
    with open(os.path.join(cfg_b, "jarvis", "patterns.db")) as f:
        assert f.read() == "PAT"
