"""Regression tests for issue #280 item 2: /api/events must not silently cap at 1,000 rows."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name


def _auth_client_with_events(tmp_path: Path, count: int) -> TestClient:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    conn.execute(
        "INSERT INTO pans(pan, label, is_primary, created_at) VALUES (?, ?, ?, ?)",
        ("ABCDE1234F", "Primary", 1, "2025-01-01T00:00:00+00:00"),
    )
    acc_id = conn.execute(
        "INSERT INTO accounts(institution, external_id, kind, owner_pan, created_at) VALUES (?, ?, ?, ?, ?)",
        ("Zerodha", "ZR-1", "demat", "ABCDE1234F", "2025-01-01T00:00:00+00:00"),
    ).lastrowid
    inst_id = conn.execute(
        "INSERT INTO instruments(isin, ticker, name, kind) VALUES (?, ?, ?, ?)",
        ("INE002A01018", "RELIANCE", "Reliance Industries Ltd", "equity"),
    ).lastrowid
    start = date(2021, 1, 1)
    rows = [
        (
            acc_id,
            inst_id,
            "BUY",
            (start + timedelta(days=idx % 1200)).isoformat(),
            "1",
            "100.00",
            "100.00",
            "0",
            "manual",
            f"bulk-{idx}",
            "2025-01-01T00:00:00+00:00",
        )
        for idx in range(count)
    ]
    conn.executemany(
        """
        INSERT INTO ledger_events(
            account_id, instrument_id, event_type, trade_date,
            quantity, price, amount, fees, source_kind, dedup_key, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    sess = create_session(conn, scope="full")
    conn.commit()
    conn.close()

    app = create_app(cfg)
    client = TestClient(app, base_url="https://localhost")
    client.cookies.set(session_cookie_name(cfg), sess.session_id)
    return client


def test_events_endpoint_returns_all_rows_beyond_1000_by_default(tmp_path: Path) -> None:
    client = _auth_client_with_events(tmp_path, 1050)
    resp = client.get("/api/events")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 1050

    limited = client.get("/api/events?limit=25")
    assert limited.status_code == 200
    assert len(limited.json()) == 25
