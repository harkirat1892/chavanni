"""Regression tests for issue #278: CLI tracebacks and misleading messages.

All PANs, names and statements are made up.
"""

from __future__ import annotations

import errno
import sqlite3
from pathlib import Path

import pytest

from chavanni import __version__
from chavanni.cli import ext as cli_ext
from chavanni.cli import main as cli_main
from chavanni.core.config import Config
from chavanni.core.db.connect import (
    LEGACY_PRESQUASH_SCHEMA_VERSION,
    SCHEMA_VERSION,
    SchemaVersionError,
    connect_rw,
    verify_schema_version,
)
from chavanni.core.db.migrate import MIGRATIONS_DIR, inspect_database, migrate
from chavanni.core.db.restore import restore_database
from chavanni.core.ingest.file_guidance import build_unknown_file_info
from chavanni.core.ingest.parsers.interface import SUPPORTED_SOURCE_KINDS
from chavanni.core.secrets import list_secret_names

PAN = "ABCDE1234F"


def _setup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, init_db: bool = True) -> Config:
    data = tmp_path / "data"
    cfg_dir = tmp_path / "cfg"
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(data))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(cfg_dir))
    cfg = Config.load(data_dir=data, config_dir=cfg_dir)
    cfg.ensure_dirs()
    if init_db:
        migrate(cfg.db_path)
    return cfg


def _make_legacy_v11_db(db_path: Path) -> None:
    """Create a pre-squash 0.1.0/0.2.0 database (001_initial.sql schema with user_version = 11)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript((MIGRATIONS_DIR / "001_initial.sql").read_text(encoding="utf-8"))
        conn.execute(
            "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, 'Me', 1, '2026-01-01')",
            (PAN,),
        )
        conn.execute(f"PRAGMA user_version = {LEGACY_PRESQUASH_SCHEMA_VERSION}")
        conn.commit()
    finally:
        conn.close()


# ----------------------------------------------------------------------------------------------
# 1. Pre-squash 0.1.0 / 0.2.0 (user_version 11) upgrade & future v11 guard
# ----------------------------------------------------------------------------------------------


def test_legacy_v11_db_migrates_cleanly_via_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _setup_env(tmp_path, monkeypatch, init_db=False)
    _make_legacy_v11_db(cfg.db_path)

    # Non-service command refuses with a migrate hint, never "Upgrade Chavanni".
    with pytest.raises(SystemExit) as excinfo:
        cli_main.main(["pans"])
    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "chavanni migrate" in err
    assert "Upgrade Chavanni" not in err

    # `chavanni migrate --yes` upgrades cleanly to current SCHEMA_VERSION and preserves data.
    cli_main.main(["migrate", "--yes"])
    out = capsys.readouterr().out
    assert f"schema version {SCHEMA_VERSION}" in out

    state = inspect_database(cfg.db_path)
    assert state.version == SCHEMA_VERSION
    assert not state.legacy_presquash

    conn = connect_rw(cfg.db_path)
    try:
        pans = [r[0] for r in conn.execute("SELECT pan FROM pans").fetchall()]
        assert pans == [PAN]
    finally:
        conn.close()


def test_legacy_v11_db_rejected_even_if_future_release_reaches_v11(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "legacy.db"
    _make_legacy_v11_db(db_path)

    monkeypatch.setattr("chavanni.core.db.connect.SCHEMA_VERSION", LEGACY_PRESQUASH_SCHEMA_VERSION)
    conn = sqlite3.connect(str(db_path))
    try:
        with pytest.raises(SchemaVersionError, match="0.1.0/0.2.0"):
            verify_schema_version(conn)
    finally:
        conn.close()


def test_genuine_future_v11_db_still_asks_to_upgrade_chavanni(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _setup_env(tmp_path, monkeypatch, init_db=True)
    # Current DB has post-squash v2+ tables; bumping user_version to 11 simulates a future release.
    conn = sqlite3.connect(str(cfg.db_path))
    try:
        conn.execute(f"PRAGMA user_version = {LEGACY_PRESQUASH_SCHEMA_VERSION}")
        conn.commit()
    finally:
        conn.close()

    with pytest.raises(SystemExit) as excinfo:
        cli_main.main(["migrate", "--yes"])
    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "newer than this version of Chavanni supports" in err
    assert "Upgrade Chavanni" in err


def test_restore_upgrades_legacy_v11_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _setup_env(tmp_path, monkeypatch, init_db=True)
    backup = tmp_path / "legacy_backup.db"
    _make_legacy_v11_db(backup)

    res = restore_database(cfg, backup)
    assert res.source_version == 1
    assert res.restored_version == SCHEMA_VERSION


# ----------------------------------------------------------------------------------------------
# 2. mcp-token revoke / pause / resume report busy DB instead of "Active token not found"
# ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("action", "fn_name", "past"),
    [
        ("revoke", "revoke_mcp_token", "revoked"),
        ("pause", "pause_mcp_token", "paused"),
        ("resume", "resume_mcp_token", "resumed"),
    ],
)
def test_mcp_token_actions_report_busy_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    action: str,
    fn_name: str,
    past: str,
) -> None:
    _setup_env(tmp_path, monkeypatch)

    def _boom(_conn: sqlite3.Connection, _token_id: int) -> bool:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cli_main, fn_name, _boom)

    with pytest.raises(SystemExit) as excinfo:
        cli_main.main(["mcp-token", action, "1"])
    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert f"The database is busy; the token was NOT {past}. Try again." in err
    assert "not found" not in err.lower()


# ----------------------------------------------------------------------------------------------
# 3. Busy database / full disk / read-only folder emit a single error line, no traceback
# ----------------------------------------------------------------------------------------------


def test_cli_catches_busy_db_and_oserror_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _setup_env(tmp_path, monkeypatch)

    def _busy(*_args: object, **_kwargs: object) -> object:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cli_main, "create_mcp_token", _busy)
    with pytest.raises(SystemExit) as excinfo:
        cli_main.main(["mcp-token", "create", "--label", "test"])
    assert excinfo.value.code == 1
    err = capsys.readouterr().err.strip()
    assert err == "Error: The database is busy (another process is writing to it). Try again."

    def _enospc(*_args: object, **_kwargs: object) -> object:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(cli_main, "create_mcp_token", _enospc)
    with pytest.raises(SystemExit) as excinfo2:
        cli_main.main(["mcp-token", "create", "--label", "test"])
    assert excinfo2.value.code == 1
    err2 = capsys.readouterr().err.strip()
    assert err2.startswith("Error: ")
    assert "No space left on device" in err2


# ----------------------------------------------------------------------------------------------
# 4. Smaller CLI & message fixes
# ----------------------------------------------------------------------------------------------


def test_help_hides_desktop_helper_and_version_flag_works(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli_main.main(["--help"])
    assert excinfo.value.code == 0
    help_out = capsys.readouterr().out
    assert "==SUPPRESS==" not in help_out
    assert "desktop-helper" not in help_out

    with pytest.raises(SystemExit) as excinfo2:
        cli_main.main(["--version"])
    assert excinfo2.value.code == 0
    ver_out = capsys.readouterr().out.strip()
    assert ver_out == f"chavanni {__version__}"


def test_secret_set_rejects_empty_and_whitespace_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _setup_env(tmp_path, monkeypatch)

    for blank in ("", "   "):
        monkeypatch.setattr("getpass.getpass", lambda _prompt="", v=blank: v)
        with pytest.raises(SystemExit) as excinfo:
            cli_main.main(["secret", "set", "MY_KEY"])
        assert excinfo.value.code == 1
        err = capsys.readouterr().err
        assert "can't be empty" in err

    conn = connect_rw(cfg.db_path)
    try:
        assert list_secret_names(conn) == []
    finally:
        conn.close()


def test_import_source_help_and_invalid_value_lists_valid_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _setup_env(tmp_path, monkeypatch)

    with pytest.raises(SystemExit) as excinfo:
        cli_main.main(["import", "--help"])
    assert excinfo.value.code == 0
    help_out = capsys.readouterr().out
    assert "zerodha_tradebook" in help_out
    assert "chavanni_csv" in help_out

    sample_file = tmp_path / "sample.csv"
    sample_file.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo2:
        cli_main.main(["import", str(sample_file), "--source", "not_a_real_source"])
    assert excinfo2.value.code == 1
    err = capsys.readouterr().err
    assert "Unsupported source_kind 'not_a_real_source'" in err
    for kind in SUPPORTED_SOURCE_KINDS:
        assert kind in err


def test_file_guidance_uses_a_file_not_an_file() -> None:
    info = build_unknown_file_info(b"\x00\x01\x02\x03binaryjunk", "mystery.bin")
    text = info.message.lower()
    assert "an file" not in text
    assert "a file" in text


@pytest.mark.parametrize("bad_timeout", ["0", "-1", "31", "nan", "inf"])
def test_ext_test_rejects_invalid_timeout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], bad_timeout: str
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli_main.main(["ext", "test", str(tmp_path), "--timeout", bad_timeout])
    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert "--timeout" in err


def test_ext_test_missing_settings_file_gives_clear_message(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.json"
    with pytest.raises(ValueError, match="Settings file not found") as excinfo:
        cli_ext._load_json_arg(str(missing))
    assert "Expecting value" not in str(excinfo.value)


def test_recommitting_zerodha_tradebook_does_not_print_missing_pan_blocker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _setup_env(tmp_path, monkeypatch)
    csv_path = tmp_path / "tradebook-EQ.csv"
    csv_path.write_text(
        "symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time\n"
        "INFY,INE009A01021,2025-04-10,NSE,EQ,EQ,buy,false,10,1500.00,T1,O1,2025-04-10T10:00:00\n",
        encoding="utf-8",
    )

    # First commit with --pan succeeds.
    cli_main.main(["import", str(csv_path), "--pan", PAN, "--commit"])
    first_out = capsys.readouterr().out
    assert "Committed import #" in first_out

    # Committing the exact same file again without --pan must NOT print "Missing before commit".
    cli_main.main(["import", str(csv_path), "--commit"])
    second_out = capsys.readouterr().out
    assert "Missing before commit" not in second_out
    assert "Choose a PAN" not in second_out
    assert "Committed import #" in second_out
