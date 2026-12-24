"""Focused tests for Chunk 1 of issue #208: desktop foundations and helper protocol."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from chavanni import __version__
from chavanni.cli import main as cli_main
from chavanni.cli import start as start_cli
from chavanni.core import backup_folders, updates
from chavanni.core import clock as core_clock
from chavanni.core.config import Config
from chavanni.core.data_mode import write_active_mode
from chavanni.core.db.backup import integrity_problems
from chavanni.core.db.connect import connect_rw, write_tx
from chavanni.core.db.migrate import migrate
from chavanni.core.ingest import limited_child
from chavanni.core.ledger_export import export_ledger_archive, parse_ledger_export
from chavanni.core.settings import get_app_settings
from chavanni.web.runtime_state import RuntimeRecord, WebProcessLock, write_runtime_record


@pytest.fixture(autouse=True)
def _fake_spa_static_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Provide a self-contained fake frontend build so tests pass on clean CI checkouts."""
    static_dir = tmp_path / "_fake_static"
    static_dir.mkdir(parents=True, exist_ok=True)
    (static_dir / "index.html").write_text("<!doctype html><html></html>\n", encoding="utf-8")
    monkeypatch.setattr(start_cli.spa, "STATIC_DIR", static_dir)
    return static_dir


def _cfg(tmp_path: Path, name: str = "data", *, init_db: bool = True) -> Config:
    cfg = Config.load(data_dir=tmp_path / name, config_dir=tmp_path / f"{name}-cfg")
    if init_db:
        cfg.ensure_dirs()
        migrate(cfg.db_path)
    return cfg


def _read_ndjson_fd(read_fd: int) -> list[dict[str, Any]]:
    chunks: list[bytes] = []
    try:
        while True:
            chunk = os.read(read_fd, 4096)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(read_fd)
    text = b"".join(chunks).decode("utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _stored_started_version(cfg: Config) -> str | None:
    conn = connect_rw(cfg.db_path)
    try:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = ?",
            (start_cli.LAST_STARTED_VERSION_KEY,),
        ).fetchone()
        return str(row[0]) if row is not None else None
    finally:
        conn.close()


# --- 1. Module entrypoint -----------------------------------------------------------------------


def test_python_m_chavanni_help() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "chavanni", "--help"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0
    assert "usage: chavanni" in proc.stdout


# --- 2. Bytecode suppression in limited_child ---------------------------------------------------


def test_limited_child_suppresses_bytecode(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _FakeStdin:
        closed = False

        def write(self, data: bytes) -> int:
            return len(data)

        def close(self) -> None:
            self.closed = True

    class _FakeStdout:
        def __init__(self) -> None:
            self._done = False

        def read(self, _size: int = -1) -> bytes:
            if self._done:
                return b""
            self._done = True
            return b'{"ok":true,"value":{"parsed":1}}'

        def close(self) -> None:
            pass

    class _FakePopen:
        def __init__(self, args: list[str], **kwargs: Any) -> None:
            captured["args"] = args
            captured["env"] = kwargs.get("env")
            self.pid = 999999
            self.stdin = _FakeStdin()
            self.stdout = _FakeStdout()
            self.returncode = 0

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def kill(self) -> None:
            pass

    monkeypatch.setattr(limited_child.subprocess, "Popen", _FakePopen)
    monkeypatch.setattr(limited_child, "_process_rss_bytes", lambda _pid: None)

    result = limited_child.run_limited_job(
        "dummy",
        b"bytes",
        refusal_message="refused",
    )
    assert result == {"parsed": 1}
    assert "-P" in captured["args"]
    assert "-B" in captured["args"]
    assert captured["env"]["PYTHONDONTWRITEBYTECODE"] == "1"


# --- 3. Update check helper ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("v0.3.4", (0, 3, 4)),
        ("0.3.4", (0, 3, 4)),
        ("v1.20.300", (1, 20, 300)),
        ("  v2.0.1  ", (2, 0, 1)),
        ("v0.3.4-rc1", None),
        ("v0.3.4+build1", None),
        ("v0.3", None),
        ("v0.3.4/../../evil", None),
        ("https://evil.example/v0.3.4", None),
        ("v١.٢.٣", None),
        ("", None),
    ],
)
def test_parse_semver(tag: str, expected: tuple[int, int, int] | None) -> None:
    assert updates.parse_semver(tag) == expected


def test_release_url_for_tag_uses_trusted_repo_only() -> None:
    assert (
        updates.release_url_for_tag("0.4.0")
        == f"https://github.com/{updates.GITHUB_REPO}/releases/tag/v0.4.0"
    )
    assert (
        updates.release_url_for_tag("v1.2.3")
        == f"https://github.com/{updates.GITHUB_REPO}/releases/tag/v1.2.3"
    )
    assert updates.release_url_for_tag("v1.2.3-beta") is None
    assert updates.release_url_for_tag("javascript:alert(1)") is None


def test_check_for_update_caches_and_force_bypasses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path, init_db=False)
    monkeypatch.delenv("CHAVANNI_NO_UPDATE_CHECK", raising=False)
    now = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    monkeypatch.setattr(updates, "now_utc", lambda: now)

    calls: list[dict[str, Any]] = []

    def _fake_get(url: str, **kwargs: Any) -> httpx.Response:
        calls.append({"url": url, **kwargs})
        req = httpx.Request("GET", url)
        return httpx.Response(
            200,
            request=req,
            json={
                "tag_name": "v0.4.0",
                "html_url": "https://evil.example/phishing",
            },
        )

    monkeypatch.setattr(updates.httpx, "get", _fake_get)

    first = updates.check_for_update(cfg, current_version="0.3.4")
    assert len(calls) == 1
    assert calls[0]["url"] == updates.LATEST_RELEASE_API_URL
    assert calls[0]["follow_redirects"] is False
    assert first["update_available"] is True
    assert first["latest_version"] == "0.4.0"
    assert first["release_url"] == f"https://github.com/{updates.GITHUB_REPO}/releases/tag/v0.4.0"
    assert first["disabled"] is False
    assert first["error"] is None

    cache_path = cfg.locks_dir / updates.UPDATE_CACHE_FILENAME
    assert cache_path.is_file()
    assert stat.S_IMODE(cache_path.stat().st_mode) == 0o600

    # Within 24h TTL -> cache hit, no network call.
    monkeypatch.setattr(updates, "now_utc", lambda: now + timedelta(hours=12))
    second = updates.check_for_update(cfg, current_version="0.3.4")
    assert len(calls) == 1
    assert second["latest_version"] == "0.4.0"
    assert second["update_available"] is True

    # force=True bypasses cache.
    third = updates.check_for_update(cfg, force=True, current_version="0.3.4")
    assert len(calls) == 2
    assert third["latest_version"] == "0.4.0"

    # Past 24h TTL -> refreshes.
    monkeypatch.setattr(updates, "now_utc", lambda: now + timedelta(hours=25))
    fourth = updates.check_for_update(cfg, current_version="0.4.0")
    assert len(calls) == 3
    assert fourth["update_available"] is False


def test_check_for_update_opt_out_and_offline_safety(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path, init_db=False)
    monkeypatch.setenv("CHAVANNI_NO_UPDATE_CHECK", "1")

    def _fail_get(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("network should not be called when opted out")

    monkeypatch.setattr(updates.httpx, "get", _fail_get)
    disabled = updates.check_for_update(cfg, force=True, current_version="0.3.4")
    assert disabled == {
        "current_version": "0.3.4",
        "latest_version": None,
        "update_available": False,
        "release_url": None,
        "checked_at": None,
        "disabled": True,
        "error": None,
    }

    monkeypatch.delenv("CHAVANNI_NO_UPDATE_CHECK")

    def _offline_get(*_args: Any, **_kwargs: Any) -> Any:
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(updates.httpx, "get", _offline_get)
    offline = updates.check_for_update(cfg, current_version="0.3.4")
    assert offline["disabled"] is False
    assert offline["update_available"] is False
    assert offline["latest_version"] is None
    assert offline["release_url"] is None
    assert "offline" in str(offline["error"])


def test_check_for_update_sample_mode_zero_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path, init_db=False)
    monkeypatch.delenv("CHAVANNI_NO_UPDATE_CHECK", raising=False)
    write_active_mode(cfg, "sample")

    def _fail_get(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("network must not be called in sample mode")

    monkeypatch.setattr(updates.httpx, "get", _fail_get)
    expected = {
        "current_version": "0.3.4",
        "latest_version": None,
        "update_available": False,
        "release_url": None,
        "checked_at": None,
        "disabled": True,
        "error": "Update checks are disabled while Sample data mode is active.",
    }
    assert updates.check_for_update(cfg, force=False, current_version="0.3.4") == expected
    assert updates.check_for_update(cfg, force=True, current_version="0.3.4") == expected


# --- 4. Pre-upgrade backup on version change ----------------------------------------------------


def test_ensure_upgrade_backup_lifecycle_and_ledger_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path)
    fixed_utc = datetime(2026, 6, 1, 6, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(core_clock, "now_utc", lambda: fixed_utc)

    # Brand-new DB writes marker and creates NO backup.
    res_new = start_cli.ensure_upgrade_backup(
        cfg,
        is_new_db=True,
        migration_backed_up=False,
        current_version="0.3.3",
    )
    assert res_new is None
    assert _stored_started_version(cfg) == "0.3.3"
    assert not (cfg.backups_dir / start_cli.PRE_UPGRADE_DIRNAME).exists()

    # Same version creates NO backup.
    res_same = start_cli.ensure_upgrade_backup(
        cfg,
        is_new_db=False,
        migration_backed_up=False,
        current_version="0.3.3",
    )
    assert res_same is None
    assert not (cfg.backups_dir / start_cli.PRE_UPGRADE_DIRNAME).exists()

    # Upgrading 0.3.3 -> 0.3.4 creates a checked backup in backups/pre-upgrade/.
    res_upgrade = start_cli.ensure_upgrade_backup(
        cfg,
        is_new_db=False,
        migration_backed_up=False,
        current_version="0.3.4",
    )
    assert res_upgrade is not None
    assert res_upgrade.parent == cfg.backups_dir / start_cli.PRE_UPGRADE_DIRNAME
    assert res_upgrade.name.startswith("chavanni-v0.3.3-to-v0.3.4-")
    assert res_upgrade.is_file()
    bconn = sqlite3.connect(str(res_upgrade))
    try:
        assert integrity_problems(bconn) == []
    finally:
        bconn.close()
    assert _stored_started_version(cfg) == "0.3.4"

    # Settings backup list includes pre-upgrade backups alongside daily/monthly/pre-migration.
    listed = backup_folders.list_backup_files(cfg)
    pre_upgrade_entries = [entry for entry in listed if entry["kind"] == "pre-upgrade"]
    assert len(pre_upgrade_entries) == 1
    assert pre_upgrade_entries[0]["name"] == res_upgrade.name
    assert pre_upgrade_entries[0]["verified"] is True
    assert pre_upgrade_entries[0]["restore_command"] is not None

    # When migration_backed_up=True, skip duplicate backup but still update marker.
    before_files = set((cfg.backups_dir / start_cli.PRE_UPGRADE_DIRNAME).iterdir())
    res_mig = start_cli.ensure_upgrade_backup(
        cfg,
        is_new_db=False,
        migration_backed_up=True,
        current_version="0.3.5",
    )
    assert res_mig is None
    assert set((cfg.backups_dir / start_cli.PRE_UPGRADE_DIRNAME).iterdir()) == before_files
    assert _stored_started_version(cfg) == "0.3.5"

    # Internal key is never exposed in Settings API and does not break ledger export.
    conn = connect_rw(cfg.db_path)
    try:
        assert start_cli.LAST_STARTED_VERSION_KEY not in get_app_settings(conn)
        archive_bytes = export_ledger_archive(conn)
        parsed = parse_ledger_export(archive_bytes)
        exported_keys = {row["key"] for row in parsed.tables["app_settings"]}
        assert start_cli.LAST_STARTED_VERSION_KEY not in exported_keys
    finally:
        conn.close()


def test_ensure_upgrade_backup_missing_marker_and_failure_aborts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path)

    # Existing DB with missing marker (e.g. CLI install upgrading to desktop).
    res = start_cli.ensure_upgrade_backup(
        cfg,
        is_new_db=False,
        migration_backed_up=False,
        current_version="0.3.4",
    )
    assert res is not None
    assert res.name.startswith("chavanni-vunknown-to-v0.3.4-")
    assert _stored_started_version(cfg) == "0.3.4"

    # Backup write failure must raise StartError and NOT update _last_started_version.
    def _boom(*_args: Any, **_kwargs: Any) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(start_cli, "write_checked_backup", _boom)
    with pytest.raises(start_cli.StartError, match="disk full"):
        start_cli.ensure_upgrade_backup(
            cfg,
            is_new_db=False,
            migration_backed_up=False,
            current_version="0.3.5",
        )
    assert _stored_started_version(cfg) == "0.3.4"


# --- 5. --status-fd NDJSON protocol -------------------------------------------------------------


def test_status_fd_emits_starting_and_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path)
    # Seed an older started version so upgrade_backup is populated in ready event.
    conn = connect_rw(cfg.db_path)
    try:
        with write_tx(conn):
            conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
                (start_cli.LAST_STARTED_VERSION_KEY, "0.3.3", "2026-01-01T00:00:00+00:00"),
            )
    finally:
        conn.close()

    monkeypatch.setattr(start_cli, "check_frontend_built", lambda: tmp_path / "index.html")

    async def _fake_serve(self: Any, sockets: Any = None) -> None:
        self._on_ready()

    monkeypatch.setattr(start_cli._StartUvicornServer, "serve", _fake_serve)

    read_fd, write_fd = os.pipe()
    rc = start_cli.run_start_command(
        cfg,
        port=0,
        no_browser=True,
        status_fd=write_fd,
    )
    assert rc == 0
    events = _read_ndjson_fd(read_fd)
    assert [e["event"] for e in events] == ["starting", "ready"]
    assert events[0]["pid"] == os.getpid()
    assert events[0]["data_dir"] == str(cfg.data_dir)
    assert events[0]["config_dir"] == str(cfg.config_dir)
    assert events[0]["version"] == __version__
    assert events[1]["url"].startswith("http://chavanni.localhost:")
    assert isinstance(events[1]["port"], int)
    assert events[1]["pid"] == os.getpid()
    assert events[1]["instance_id"]
    assert events[1]["data_dir"] == str(cfg.data_dir)
    assert events[1]["upgrade_backup"] is not None
    assert Path(events[1]["upgrade_backup"]).is_file()


def test_status_fd_emits_reopened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path)
    lock = WebProcessLock.acquire(cfg)
    assert lock is not None
    try:
        record = RuntimeRecord(
            mode="start",
            status="ready",
            pid=42424,
            host="chavanni.localhost",
            port=8765,
            hostname="localhost",
            started_at="2026-06-01T00:00:00+00:00",
            updated_at="2026-06-01T00:00:00+00:00",
            instance_id="live-instance",
        )
        write_runtime_record(cfg, record, exclusive=True)
        monkeypatch.setattr(start_cli, "check_frontend_built", lambda: tmp_path / "index.html")
        monkeypatch.setattr(start_cli, "verify_running_start_instance", lambda *_a, **_kw: True)

        read_fd, write_fd = os.pipe()
        rc = start_cli.run_start_command(cfg, no_browser=True, status_fd=write_fd)
        assert rc == 0
        events = _read_ndjson_fd(read_fd)
        assert events == [
            {
                "event": "reopened",
                "url": "http://chavanni.localhost:8765",
                "port": 8765,
                "pid": 42424,
                "data_dir": str(cfg.data_dir),
            }
        ]
    finally:
        lock.release()


def test_status_fd_emits_error_on_start_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(
        start_cli,
        "check_frontend_built",
        lambda: (_ for _ in ()).throw(start_cli.StartError("frontend missing")),
    )

    read_fd, write_fd = os.pipe()
    with pytest.raises(start_cli.StartError, match="frontend missing"):
        start_cli.run_start_command(cfg, no_browser=True, status_fd=write_fd)
    events = _read_ndjson_fd(read_fd)
    assert events == [{"event": "error", "message": "frontend missing"}]


def test_status_fd_emits_error_on_early_cli_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(tmp_path / "cfg"))

    read_fd, write_fd = os.pipe()
    with pytest.raises(SystemExit) as exc_info:
        cli_main.main(["--sample", "start", "--no-browser", "--status-fd", str(write_fd)])
    assert exc_info.value.code == 1
    events = _read_ndjson_fd(read_fd)
    assert len(events) == 1
    assert events[0]["event"] == "error"
    assert "--sample" in events[0]["message"]


# --- 6. desktop-helper JSON CLI commands --------------------------------------------------------


def test_desktop_helper_paths_clean_json_and_no_db_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "fresh-data"
    config_dir = tmp_path / "fresh-cfg"
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(config_dir))

    cli_main.main(["desktop-helper", "paths"])
    captured = capsys.readouterr()
    assert "Data source:" not in captured.out
    payload = json.loads(captured.out)
    assert payload == {
        "data_dir": str(data_dir),
        "config_dir": str(config_dir),
        "backups_dir": str(data_dir / "backups"),
        "logs_dir": str(data_dir / "logs"),
        "version": __version__,
    }
    assert not (data_dir / "chavanni.db").exists()


def test_desktop_helper_backup_clean_json_with_second_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "cfg"
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(config_dir))

    cli_main.main(["desktop-helper", "backup"])
    captured = capsys.readouterr()
    assert "Data source:" not in captured.out
    payload = json.loads(captured.out)
    assert payload["status"] == "ok"
    assert payload["error"] is None
    assert payload["backups_dir"] == str(data_dir / "backups")
    assert payload["summary"]["integrity"] == "ok"
    assert payload["summary"]["second_backup"]["status"] == "not_configured"


def test_desktop_helper_check_update_and_sample_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "cfg"
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("CHAVANNI_NO_UPDATE_CHECK", "1")

    cli_main.main(["desktop-helper", "check-update", "--force"])
    captured = capsys.readouterr()
    assert "Data source:" not in captured.out
    payload = json.loads(captured.out)
    assert payload["disabled"] is True
    assert payload["current_version"] == __version__
    assert not (data_dir / "chavanni.db").exists()

    with pytest.raises(SystemExit) as exc_info:
        cli_main.main(["--sample", "desktop-helper", "paths"])
    assert exc_info.value.code == 1


def test_start_reopen_only_exits_cleanly_when_not_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "fresh-reopen-data"
    config_dir = tmp_path / "fresh-reopen-cfg"
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(config_dir))
    monkeypatch.setattr(start_cli, "has_gui_session", lambda: True)

    with pytest.raises(SystemExit) as exc_info:
        cli_main.main(["start", "--reopen-only"])
    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "Chavanni is not running." in captured.err
    assert not (data_dir / "chavanni.db").exists()
    assert not (data_dir / "locks").exists()


def test_status_fd_emits_browser_error_when_open_in_browser_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(start_cli, "has_gui_session", lambda: True)
    monkeypatch.setattr(start_cli, "open_in_browser", lambda _path: False)

    async def _fake_serve(self: Any, sockets: Any = None) -> None:
        self._on_ready()

    monkeypatch.setattr(start_cli._StartUvicornServer, "serve", _fake_serve)

    read_fd, write_fd = os.pipe()
    rc = start_cli.run_start_command(
        cfg,
        port=0,
        no_browser=False,
        status_fd=write_fd,
    )
    assert rc == 0
    events = _read_ndjson_fd(read_fd)
    assert [e["event"] for e in events] == ["starting", "ready", "browser_error"]
    assert events[2]["url"] == events[1]["url"]
    assert events[1]["url"] in events[2]["message"]


def test_desktop_helper_backup_skipped_in_sample_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "sample-backup-data"
    config_dir = tmp_path / "sample-backup-cfg"
    second_dir = tmp_path / "second-backup-dir"
    second_dir.mkdir()
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(config_dir))

    cfg = Config.load(data_dir=data_dir, config_dir=config_dir)
    write_active_mode(cfg, "sample")

    cli_main.main(["desktop-helper", "backup"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["status"] == "skipped"
    assert payload["summary"] is None
    assert "Sample data mode" in payload["error"]
    assert payload["backups_dir"] == str(data_dir / "backups")
    assert not (data_dir / "chavanni.db").exists()
    assert list(second_dir.iterdir()) == []


# --- 7. Linux desktop packaging & launcher regressions (issue #275) -----------------------------


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_linux_icon_svg_avoids_fe_drop_shadow_for_librsvg_compat() -> None:
    import xml.etree.ElementTree as ET

    svg_path = _REPO_ROOT / "desktop" / "assets" / "chavanni-icon.svg"
    svg_text = svg_path.read_text(encoding="utf-8")
    assert "feDropShadow" not in svg_text
    root = ET.fromstring(svg_text)
    tags = {elem.tag.split("}")[-1] for elem in root.iter()}
    assert "feDropShadow" not in tags
    assert {"feGaussianBlur", "feOffset", "feMerge"}.issubset(tags)


def test_linux_build_script_precompiles_bytecode() -> None:
    script = (_REPO_ROOT / "desktop" / "linux" / "build_linux.sh").read_text(encoding="utf-8")
    assert "-m compileall" in script
    assert '-name "*.pyc"' not in script
    assert '-name "__pycache__"' not in script


def test_linux_launcher_startup_and_tray_watcher_guards() -> None:
    src = (_REPO_ROOT / "desktop" / "linux" / "chavanni-desktop.c").read_text(encoding="utf-8")
    assert "PYTHONDONTWRITEBYTECODE" not in src
    assert '"desktop-helper", "paths"' not in src
    assert "g_bus_watch_name_on_connection" in src
    assert "on_watcher_name_vanished" in src
    assert "Opening Chavanni…" in src


@pytest.mark.skipif(sys.platform == "win32", reason="Linux shell installer test")
def test_linux_install_sh_empty_prefix_and_missing_prefix_arg(tmp_path: Path) -> None:
    install_sh = _REPO_ROOT / "desktop" / "linux" / "install.sh"

    # Build a minimal extracted portable bundle directory.
    bundle = tmp_path / "bundle"
    (bundle / "bin").mkdir(parents=True)
    launcher = bundle / "bin" / "chavanni-desktop"
    launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    launcher.chmod(0o755)
    (bundle / "python" / "bin").mkdir(parents=True)
    (bundle / "share" / "icons" / "hicolor" / "256x256" / "apps").mkdir(parents=True)
    (bundle / "share" / "icons" / "hicolor" / "256x256" / "apps" / "chavanni.png").write_bytes(b"")
    copied_install = bundle / "install.sh"
    copied_install.write_text(install_sh.read_text(encoding="utf-8"), encoding="utf-8")
    copied_install.chmod(0o755)

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    env = {
        **os.environ,
        "HOME": str(fake_home),
        "XDG_DATA_HOME": str(fake_home / ".local" / "share"),
        "XDG_CONFIG_HOME": str(fake_home / ".config"),
    }

    # 1. --prefix without a value prints a clean error, not an unbound variable crash.
    missing_val = subprocess.run(
        ["bash", str(copied_install), "--prefix"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert missing_val.returncode != 0
    assert "unbound variable" not in missing_val.stderr
    assert "--prefix requires a directory argument" in missing_val.stderr

    # 2. Existing empty directory is accepted.
    empty_prefix = fake_home / "apps" / "empty"
    empty_prefix.mkdir(parents=True)
    ok_empty = subprocess.run(
        ["bash", str(copied_install), "--prefix", str(empty_prefix)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert ok_empty.returncode == 0, ok_empty.stderr
    assert (empty_prefix / "bin" / "chavanni-desktop").is_file()
    assert (empty_prefix / ".chavanni-desktop-install").is_file()

    # 3. Re-running into the installed prefix (with marker) upgrades cleanly.
    ok_upgrade = subprocess.run(
        ["bash", str(copied_install), f"--prefix={empty_prefix}"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert ok_upgrade.returncode == 0, ok_upgrade.stderr

    # 4. Existing non-empty directory without marker is still refused.
    unrelated = fake_home / "apps" / "unrelated"
    unrelated.mkdir(parents=True)
    (unrelated / "keep.txt").write_text("do not delete", encoding="utf-8")
    refused = subprocess.run(
        ["bash", str(copied_install), "--prefix", str(unrelated)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert refused.returncode != 0
    assert "Refusing to delete existing non-empty directory" in refused.stderr
    assert (unrelated / "keep.txt").is_file()
