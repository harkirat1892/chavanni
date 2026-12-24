"""Regression tests for Docker folders, startup errors, sign-in link, and scheduler logs (#277)."""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from chavanni.cli import main as cli_mod
from chavanni.core import backup_folders, scheduler
from chavanni.core.analytics.data_health import second_backup_status
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.diagnostics import (
    attach_scheduler_log_file,
    detach_scheduler_log_file,
    get_diagnostics_ring_handler,
    read_diagnostic_logs,
    scheduler_log_path,
)
from chavanni.core.jobs import JobAlreadyRunningError
from chavanni.web.app import create_app
from chavanni.web.auth import session_cookie_name


def _make_cfg(tmp_path: Path, *, cookie_secure: bool = False) -> Config:
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "config.toml").write_text(
        f"[web]\ncookie_secure = {'true' if cookie_secure else 'false'}\n",
        encoding="utf-8",
    )
    cfg = Config.load(data_dir=data_dir, config_dir=config_dir)
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    return cfg


def test_second_backup_folder_warns_when_on_container_rootfs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    mnt = tmp_path / "mnt"
    mnt.mkdir()

    real_stat = Path.stat

    def _fake_stat(self: Path, *args, **kwargs):
        res = real_stat(self, *args, **kwargs)
        # Simulate Docker: / and /mnt share container overlayfs st_dev=999,
        # while /data is a host bind-mount with st_dev=555.
        if self == Path("/") or self == mnt:
            return SimpleNamespace(st_mode=res.st_mode, st_dev=999, st_size=res.st_size, st_mtime=res.st_mtime, st_mtime_ns=res.st_mtime_ns)
        if self == cfg.data_dir:
            return SimpleNamespace(st_mode=res.st_mode, st_dev=555, st_size=res.st_size, st_mtime=res.st_mtime, st_mtime_ns=res.st_mtime_ns)
        return res

    monkeypatch.setattr(backup_folders, "is_in_docker", lambda: True)
    monkeypatch.setattr(Path, "stat", _fake_stat)

    saved_path, warning = backup_folders.configure_second_backup_folder(
        cfg, str(mnt), confirm=True
    )
    assert saved_path == str(mnt)
    assert warning is not None
    assert "container" in warning.lower()
    assert "web" in warning and "scheduler" in warning

    conn = connect_rw(cfg.db_path)
    try:
        from chavanni.core.settings import set_app_settings

        set_app_settings(conn, {"backup_second_dir": str(mnt)}, config=cfg)
        status = second_backup_status(conn, cfg)
    finally:
        conn.close()

    assert status["same_device"] is False
    assert status["in_container_fs"] is True


def test_unwritable_data_dir_prints_one_line_with_chavanni_uid_in_docker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "ro-data"
    config_dir = tmp_path / "ro-config"
    data_dir.mkdir()
    config_dir.mkdir()

    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(config_dir))
    monkeypatch.setattr(cli_mod, "is_in_docker", lambda: True)

    def _raise_eperm(_cfg: Config, **_kwargs):
        raise PermissionError(13, "Permission denied", str(data_dir / "locks"))

    monkeypatch.setattr(cli_mod, "database_access_lock", _raise_eperm)

    with pytest.raises(SystemExit) as exc_info:
        cli_mod.main(["web"])
    assert exc_info.value.code == 1

    err_lines = [ln for ln in capsys.readouterr().err.splitlines() if ln.strip()]
    assert len(err_lines) == 1
    assert str(data_dir) in err_lines[0]
    assert "CHAVANNI_UID" in err_lines[0]
    assert "Traceback" not in err_lines[0]


def test_auth_create_session_prints_signin_link_and_redeems_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path, cookie_secure=False)
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(cfg.config_dir))
    monkeypatch.setenv("CHAVANNI_ORIGIN", "https://chavanni.example.test")

    cli_mod.main(["auth", "create-session"])
    out_lines = [ln.strip() for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    link = out_lines[-1]
    assert link.startswith("https://chavanni.example.test/api/auth/signin?code=chvs_")
    code = parse_qs(urlparse(link).query)["code"][0]

    app = create_app(cfg)
    with TestClient(app) as client:
        # GET renders the confirmation form without consuming the one-time code.
        r1 = client.get(f"/api/auth/signin?code={code}")
        assert r1.status_code == 200
        assert r1.headers.get("cache-control") == "no-store"
        assert r1.headers.get("referrer-policy") == "no-referrer"
        assert '<form method="post" action="/api/auth/signin">' in r1.text

        # Submitting the form sets a full session cookie and redirects to /.
        r2 = client.post(
            "/api/auth/signin",
            data={"code": code},
            headers={"Origin": "http://testserver"},
            follow_redirects=False,
        )
        assert r2.status_code == 303
        assert r2.headers["location"] == "/"
        assert session_cookie_name(cfg) in r2.cookies

        # The cookie authenticates API requests.
        status_resp = client.get("/api/auth/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["authenticated"] is True
        assert status_resp.json()["scope"] == "full"

        # Reusing the same one-time code is rejected.
        r3 = client.post(
            "/api/auth/signin",
            data={"code": code},
            headers={"Origin": "http://testserver"},
            follow_redirects=False,
        )
        assert r3.status_code == 403


def test_auth_create_session_raw_flag_prints_session_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _make_cfg(tmp_path)
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(cfg.data_dir))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(cfg.config_dir))

    cli_mod.main(["auth", "create-session", "--raw"])
    out_lines = [ln.strip() for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    sid = out_lines[-1]
    assert "http" not in sid
    assert len(sid) >= 32


def test_public_web_url_honors_chavanni_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_cfg(tmp_path)
    monkeypatch.setenv("CHAVANNI_ORIGIN", "https://portfolio.home.example.com/")
    assert cli_mod._public_web_url(cfg, host="0.0.0.0", port=8765) == "https://portfolio.home.example.com"

    monkeypatch.setenv("CHAVANNI_ORIGIN", "http://localhost:9123")
    assert cli_mod._public_web_url(cfg, host="0.0.0.0", port=8765) == "http://localhost:9123"

    monkeypatch.delenv("CHAVANNI_ORIGIN", raising=False)
    assert cli_mod._public_web_url(cfg, host="0.0.0.0", port=8765) == "http://localhost:8765"


def test_scheduler_emit_does_not_duplicate_when_console_handler_attached(
    capsys: pytest.CaptureFixture[str],
) -> None:
    sched_log = logging.getLogger("chavanni.scheduler")
    records: list[str] = []

    class _MemStream(logging.StreamHandler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(self.format(record))

    handler = _MemStream()
    sched_log.addHandler(handler)
    old_level = sched_log.level
    sched_log.setLevel(logging.INFO)
    try:
        scheduler._emit("[scheduler] job=backup status=ok", emit_stdout=True)
    finally:
        sched_log.removeHandler(handler)
        sched_log.setLevel(old_level)

    captured = capsys.readouterr()
    assert len(records) == 1
    assert captured.out == ""
    assert captured.err == ""


def test_scheduler_already_running_is_logged_as_info_skip(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    cfg = _make_cfg(tmp_path)

    def _busy_runner(_cfg: Config, job_name: str) -> object:
        raise JobAlreadyRunningError(f"Job '{job_name}' is already running.")

    with caplog.at_level(logging.INFO, logger="chavanni.scheduler"):
        scheduler._run_one(cfg, "sync-nav", _busy_runner, emit_stdout=False)

    assert any(
        r.levelno == logging.INFO and "status=skipped (already running)" in r.getMessage()
        for r in caplog.records
    )
    assert not any(r.levelno >= logging.WARNING for r in caplog.records)


def test_diagnostics_merges_scheduler_log_file_with_web_ring_buffer(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    ring = get_diagnostics_ring_handler()
    ring.clear()

    handler = attach_scheduler_log_file(cfg)
    assert handler is not None
    try:
        sched_log = logging.getLogger("chavanni.scheduler")
        sched_log.info("[scheduler] job=backup status=ok for ABCDE1234F")
    finally:
        detach_scheduler_log_file(handler)

    log_path = scheduler_log_path(cfg)
    assert log_path.is_file()
    mode = stat.S_IMODE(os.stat(log_path).st_mode)
    assert mode == 0o600

    # Clear the in-memory ring buffer to simulate a separate web container process.
    ring.clear()
    web_logger = logging.getLogger("chavanni.test.web_only")
    web_logger.setLevel(logging.INFO)
    web_logger.addHandler(ring)
    try:
        web_logger.info("Web container ready")
    finally:
        web_logger.removeHandler(ring)

    lines, total, _truncated, source, label = read_diagnostic_logs(cfg, log_file=None, max_lines=50)
    joined = "\n".join(lines)
    assert source == "memory"
    assert "scheduler log" in label.lower()
    assert total >= 2
    assert "Web container ready" in joined
    assert "[scheduler] job=backup status=ok" in joined
    assert "ABCDE1234F" not in joined
    assert "******234F" in joined
