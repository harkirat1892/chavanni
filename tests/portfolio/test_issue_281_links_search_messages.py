"""Regression tests for Issue #281: links, search and messages that lead nowhere."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.feeds.nse_bhavcopy import _upsert_latest, parse_bhavcopy_csv
from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name

PAN = "QQQQQ1111Q"  # allow-listed made-up sample PAN


def _make_client(tmp_path: Path) -> tuple[TestClient, sqlite3.Connection]:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    sess = create_session(conn, scope="full")
    client = TestClient(create_app(cfg), base_url="https://localhost")
    client.cookies.set(session_cookie_name(cfg), sess.session_id)
    return client, conn


def test_nse_bhavcopy_stores_company_name_and_search_finds_by_company_name(tmp_path: Path) -> None:
    client, conn = _make_client(tmp_path)
    csv_text = (
        "TradDt,ISIN,TckrSymb,SctySrs,FinInstrmNm,ClsPric,PrvsClsgPric\n"
        "2026-12-22,INE040A01034,HDFCBANK,EQ,HDFC BANK LTD,1750.50,1740.00\n"
        "2026-12-22,INE002A01018,RELIANCE,EQ,RELIANCE INDUSTRIES LTD,2950.00,2940.00\n"
    )
    rows = parse_bhavcopy_csv(csv_text)
    assert len(rows) == 2
    assert rows[0].name == "HDFC BANK LTD"
    _upsert_latest(conn, rows)

    res = client.get("/api/instruments/search", params={"q": "hdfc bank", "kind": "equity"})
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 1
    assert items[0]["ticker"] == "HDFCBANK"
    assert items[0]["name"] == "HDFC BANK LTD"

    # Compact ticker matching also works even when the row only has the ticker as name.
    conn.execute("UPDATE instruments SET name = 'HDFCBANK' WHERE ticker = 'HDFCBANK'")
    conn.commit()
    res2 = client.get("/api/instruments/search", params={"q": "hdfc bank", "kind": "equity"})
    assert res2.status_code == 200
    items2 = res2.json()
    assert len(items2) == 1
    assert items2[0]["ticker"] == "HDFCBANK"
    conn.close()


def test_custom_price_old_has_update_value_link(tmp_path: Path) -> None:
    client, conn = _make_client(tmp_path)
    created = client.post(
        "/api/manual-events",
        headers={"Origin": "https://localhost"},
        json={
            "pan": PAN,
            "account_institution": "Manual",
            "account_external_id": "CUSTOM-1",
            "kind": "custom",
            "name": "Gold Coin",
            "event_type": "BUY",
            "trade_date": "2025-01-10",
            "quantity": "1",
            "price": "10000",
            "amount": "10000",
            "fees": "0",
        },
    )
    assert created.status_code == 200, created.text
    inst_id = int(conn.execute("SELECT id FROM instruments WHERE name = 'Gold Coin'").fetchone()[0])

    res = client.get("/api/holdings")
    assert res.status_code == 200
    holdings = res.json()
    assert len(holdings) == 1
    quality = holdings[0]["quality"]
    old_reasons = [r for r in quality["reasons"] if r["code"] == "custom_price_old"]
    assert len(old_reasons) == 1
    assert old_reasons[0]["link_path"] == f"/holdings?instrument={inst_id}"
    assert old_reasons[0]["link_label"] == "Update value"
    conn.close()
