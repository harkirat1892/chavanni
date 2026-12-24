"""Regression tests for issue #276: backup safety, installation isolation, and temp cleanup."""

from __future__ import annotations

import io
import json
import os
import tarfile
import time
from pathlib import Path

import pytest

from chavanni.cli.main import main as cli_main
from chavanni.core.backup_folders import read_marker, write_marker
from chavanni.core.config import Config
from chavanni.core.db import full_backup as fb
from chavanni.core.db.backup import (
    STALE_TEMP_MAX_AGE_SECONDS,
    BackupError,
    cleanup_stale_backup_temps,
    cleanup_stale_restore_temps,
)
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.db.restore import restore_database
from chavanni.core.installation import installation_id
from chavanni.core.jobs import run_job
from chavanni.core.secrets import ensure_master_key
from chavanni.core.seed_demo import seed_demo_data

PASS = "correct horse battery staple"


def _make_install(tmp_path: Path, name: str) -> Config:
    cfg = Config.load(data_dir=tmp_path / name / "data", config_dir=tmp_path / name / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    with connect_rw(cfg.db_path) as conn:
        seed_demo_data(conn)
    ensure_master_key(cfg)
    return cfg


def test_restored_computer_keeps_own_installation_id_and_leaves_other_copies(
    tmp_path: Path,
) -> None:
    """Issue #276 #1: B restored from A's encrypted backup must not overwrite A's second-folder copies."""
    cfg_a = _make_install(tmp_path, "comp-a")
    shared_folder = tmp_path / "shared-backups"
    shared_folder.mkdir()
    write_marker(shared_folder, installation_id(cfg_a))

    with connect_rw(cfg_a.db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value, updated_at) "
            "VALUES ('backup_second_dir', ?, '2026-12-24T00:00:00+05:30')",
            (str(shared_folder),),
        )
        conn.commit()
        backup_file = tmp_path / "a-full.chavanni-backup"
        fb.create_full_backup_file(cfg_a, conn, PASS, backup_file)

    res_a = run_job(cfg_a, "backup")
    assert res_a.status == "ok"
    assert res_a.summary["second_backup"]["status"] == "ok"
    a_copies = {
        p.relative_to(shared_folder): p.read_bytes()
        for p in shared_folder.rglob("*.db")
        if p.is_file()
    }
    assert a_copies

    # Restore on computer B (which already has or gets its own installation id).
    cfg_b = Config.load(data_dir=tmp_path / "comp-b" / "data", config_dir=tmp_path / "comp-b" / "cfg")
    cfg_b.ensure_dirs()
    id_b_before = installation_id(cfg_b)
    assert id_b_before != installation_id(cfg_a)

    fb.restore_full_backup(cfg_b, backup_file, PASS)
    assert installation_id(cfg_b) == id_b_before
    assert installation_id(cfg_b) != installation_id(cfg_a)

    # B sees the same second folder via restored DB settings, but counts as another installation.
    res_b = run_job(cfg_b, "backup")
    assert res_b.status == "ok"
    assert res_b.summary["second_backup"]["status"] == "failed"
    assert "another" in str(res_b.summary["second_backup"]["error"]).lower()
    assert read_marker(shared_folder)["installation_id"] == installation_id(cfg_a)
    for rel, content in a_copies.items():
        assert (shared_folder / rel).read_bytes() == content


def test_legacy_full_backup_with_installation_id_entry_does_not_overwrite_target_id(
    tmp_path: Path,
) -> None:
    """Older backups that still carry an installation_id file must restore without copying that id."""
    cfg_a = _make_install(tmp_path, "legacy-a")
    cfg_b = Config.load(data_dir=tmp_path / "legacy-b" / "data", config_dir=tmp_path / "legacy-b" / "cfg")
    cfg_b.ensure_dirs()
    id_b = installation_id(cfg_b)

    # Build a valid encrypted full backup that includes a legacy installation_id member.
    with connect_rw(cfg_a.db_path) as conn:
        db_bytes = fb._database_bytes(conn)
        schema_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    master_key = (cfg_a.config_dir / "master.key").read_bytes()
    manifest = {
        "format": fb.FULL_BACKUP_FORMAT,
        "format_version": fb.FULL_BACKUP_FORMAT_VERSION,
        "created_at": "2026-12-24T00:00:00+00:00",
        "schema_version": schema_version,
        "includes_master_key": True,
        "includes_config": False,
        "imports": [],
    }
    legacy_file = tmp_path / "legacy.chavanni-backup"
    with legacy_file.open("wb") as out:
        writer = fb._EncryptingWriter(out, PASS)
        with tarfile.open(fileobj=writer, mode="w|") as tf:  # type: ignore[call-overload]
            for name, data in (
                ("manifest.json", json.dumps(manifest, sort_keys=True).encode("utf-8")),
                ("chavanni.db", db_bytes),
                ("master.key", master_key),
                ("installation_id", (installation_id(cfg_a) + "\n").encode("ascii")),
            ):
                fb._add_entry(tf, name, io.BytesIO(data), len(data))
        writer.finish()

    fb.restore_full_backup(cfg_b, legacy_file, PASS)
    assert installation_id(cfg_b) == id_b
    assert installation_id(cfg_b) != installation_id(cfg_a)


def test_backup_encrypted_refuses_live_db_config_and_internal_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Issue #276 #2: backup-encrypted --overwrite must refuse chavanni.db, master.key, and internal dirs."""
    cfg = _make_install(tmp_path, "guard")
    orig_db = cfg.db_path.read_bytes()
    orig_key = (cfg.config_dir / "master.key").read_bytes()

    symlink_to_db = tmp_path / "link-to-db.chavanni-backup"
    symlink_to_db.symlink_to(cfg.db_path)

    forbidden = [
        cfg.db_path,
        cfg.db_path.with_name(cfg.db_path.name + "-wal"),
        cfg.config_dir / "master.key",
        cfg.config_dir / "config.toml",
        cfg.imports_dir / "statement.pdf",
        cfg.locks_dir / "backup.lock",
        symlink_to_db,
    ]

    with connect_rw(cfg.db_path) as conn:
        for target in forbidden:
            with pytest.raises(BackupError, match="Nothing was changed"):
                fb.create_full_backup_file(cfg, conn, PASS, target, overwrite=True)

    # Also verify CLI refuses before even prompting for a passphrase.
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(cfg.config_dir))
    for target in (cfg.db_path, cfg.config_dir / "master.key"):
        with pytest.raises(SystemExit) as exc_info:
            cli_main(["backup-encrypted", str(target), "--overwrite"])
        assert exc_info.value.code == 1
        err = capsys.readouterr().err
        assert "Nothing was changed" in err

    # Live database and master key are completely untouched and still readable.
    assert cfg.db_path.read_bytes() == orig_db
    assert (cfg.config_dir / "master.key").read_bytes() == orig_key
    with connect_rw(cfg.db_path) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_stale_backup_and_restore_temp_files_are_cleaned_up(tmp_path: Path) -> None:
    """Issue #276 #3: killed backup/upgrade/restore partial copies are swept without touching active ones."""
    cfg = _make_install(tmp_path, "cleanup")
    old_mtime = time.time() - STALE_TEMP_MAX_AGE_SECONDS - 600

    daily_dir = cfg.backups_dir / "daily"
    pre_upgrade_dir = cfg.backups_dir / "pre-upgrade"
    pre_restore_dir = cfg.backups_dir / "pre-restore"
    for d in (daily_dir, pre_upgrade_dir, pre_restore_dir):
        d.mkdir(parents=True, exist_ok=True)

    stale_daily = daily_dir / ".chavanni-2026-12-20.db.abcd1234.tmp"
    stale_daily_wal = daily_dir / ".chavanni-2026-12-20.db.abcd1234.tmp-wal"
    stale_upgrade = pre_upgrade_dir / ".chavanni-v0_4_0-to-v0_5_0-20261220T100000.db.xy12.tmp"
    fresh_daily = daily_dir / ".chavanni-2026-12-24.db.fresh99.tmp"
    unrelated = daily_dir / "notes.tmp"

    for p in (stale_daily, stale_daily_wal, stale_upgrade, fresh_daily, unrelated):
        p.write_bytes(b"partial")
    for p in (stale_daily, stale_daily_wal, stale_upgrade, unrelated):
        os.utime(p, (old_mtime, old_mtime))

    stale_restore_dir = cfg.data_dir / ".restore-deadbeef1234"
    stale_restore_dir.mkdir()
    (stale_restore_dir / "staged.db").write_bytes(b"partial")
    os.utime(stale_restore_dir, (old_mtime, old_mtime))

    stale_pre_restore = pre_restore_dir / ".tmp-chavanni-pre-restore-20261220T100000-deadbeef"
    stale_pre_restore.mkdir()
    (stale_pre_restore / "chavanni.db").write_bytes(b"partial")
    os.utime(stale_pre_restore, (old_mtime, old_mtime))

    # When a restore journal is present, restore temp folders must NOT be swept.
    journal = cfg.data_dir / ".restore-journal.json"
    journal.write_text("{}", encoding="utf-8")
    assert cleanup_stale_restore_temps(cfg) == 0
    assert stale_restore_dir.exists()
    assert stale_pre_restore.exists()
    journal.unlink()

    # Running a backup sweeps all stale partial backup & restore files while keeping fresh/unrelated ones.
    res = run_job(cfg, "backup")
    assert res.status == "ok"
    assert not stale_daily.exists()
    assert not stale_daily_wal.exists()
    assert not stale_upgrade.exists()
    assert not stale_restore_dir.exists()
    assert not stale_pre_restore.exists()
    assert fresh_daily.exists()
    assert unrelated.exists()

    # Running restore_database immediately sweeps even a brand-new orphaned data/.restore-* folder.
    recent_orphan = cfg.data_dir / ".restore-recent99"
    recent_orphan.mkdir()
    (recent_orphan / "partial.db").write_bytes(b"partial")
    daily_backup = Path(str(res.summary["backup_path"]))
    restore_database(cfg, daily_backup)
    assert not recent_orphan.exists()
    assert cleanup_stale_backup_temps(daily_dir, max_age_seconds=0) >= 1
    assert not fresh_daily.exists()
