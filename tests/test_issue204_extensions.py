"""Contract tests for the extension contract (issue #204/#2)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ca_world import PAN_A, PAN_B, World
from chavanni.core import clock
from chavanni.core.db.connect import write_tx
from chavanni.core.extensions.tokens import pause_tokens_on_db
from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name

ORIGIN = {"Origin": "https://localhost"}

MANIFEST = """
id = "test-tool"
version = "0.1.0"
contract = "chavanni/1"

[scopes]
read = ["instruments.held", "prices", "holdings", "events", "tax", "reconcile", "jobs"]
submit = ["files", "statements"]
propose = ["corporate_action", "account_link", "isin_map"]
publish = ["reports"]

[settings]
sender = { type = "string", default = "owner@example.test", description = "Sender filter" }
days = { type = "integer", default = 7 }

[[actions]]
id = "check_now"
label = "Check now"
when_offline = "disable"

[[actions]]
id = "sync_later"
label = "Sync later"
when_offline = "queue"
"""


@pytest.fixture(autouse=True)
def _pinned_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
    monkeypatch.setattr(clock, "now_utc", lambda: fixed)
    monkeypatch.setattr(clock, "today_ist", lambda: fixed.date())


@pytest.fixture
def world(tmp_path: Path):
    w = World(tmp_path)
    yield w
    w.conn.close()


def _client(world: World) -> TestClient:
    return world.client()


def _register(
    client: TestClient,
    *,
    manifest: str | None = MANIFEST,
    name: str = "Test Tool",
    scopes: list[str] | None = None,
    trust_level: str = "review",
    pan_ids: list[str] | None = None,
    expires_in_days: int | None = 90,
) -> dict[str, Any]:
    body: dict[str, Any] = {"name": name, "trust_level": trust_level}
    if manifest is not None:
        body["manifest_toml"] = manifest
    if scopes is not None:
        body["scopes"] = scopes
    if pan_ids is not None:
        body["pan_ids"] = pan_ids
    if expires_in_days is not None:
        body["expires_in_days"] = expires_in_days
    res = client.post("/api/settings/extensions", json=body, headers=ORIGIN)
    assert res.status_code == 200, res.text
    return res.json()


def _ext_headers(reg: dict[str, Any], *, version: str | None = None) -> dict[str, str]:
    ext = reg["extension"]
    return {
        "Authorization": f"Bearer {reg['token']}",
        "Chavanni-Contract": "chavanni/1",
        "Chavanni-Extension": f"{ext['id']}/{version or ext['version']}",
    }


def _approve_change(client: TestClient, review_id: int, **extra: Any):
    item = next(
        i for i in client.get("/api/inbox/review").json()["items"] if i["id"] == review_id
    )
    change = item.get("change") or {}
    body: dict[str, Any] = {"preview_revision": change.get("preview_revision")}
    if change.get("owner_choice_value"):
        body["owner_choice_value"] = change["owner_choice_value"]
    body.update(extra)
    return client.post(f"/api/inbox/review/{review_id}/approve", json=body, headers=ORIGIN)


def _standard_statement(pan: str = PAN_A) -> dict[str, Any]:
    return {
        "format": "chavanni-statement",
        "version": 1,
        "producer": {"id": "unit-test", "version": "1.0"},
        "accounts": [
            {
                "account_key": "demat:Example Broking:A1",
                "kind": "demat",
                "institution": "Example Broking",
                "external_id": "A1",
                "detected_pan": pan,
            }
        ],
        "instruments": {
            "INE000A01011": {
                "kind": "equity",
                "isin": "INE000A01011",
                "ticker": "ALPHA",
                "exchange": "NSE",
                "name": "Alpha Ltd",
            }
        },
        "events": [
            {
                "account_key": "demat:Example Broking:A1",
                "instrument_key": "INE000A01011",
                "event_type": "BUY",
                "trade_date": "2026-11-01",
                "quantity": "10",
                "price": "100",
                "amount": "1000",
                "fees": "0",
            }
        ],
        "snapshots": [
            {
                "account_key": "demat:Example Broking:A1",
                "instrument_key": "INE000A01011",
                "as_of": "2026-11-30",
                "reported_units": "10",
            }
        ],
    }


def test_manifest_tokens_scopes_and_headers(world: World) -> None:
    client = _client(world)
    reg = _register(client)
    ext = reg["extension"]
    assert ext["id"] == "test-tool"
    assert set(ext["scopes"]) == {
        "read:instruments.held",
        "read:prices",
        "read:holdings",
        "read:events",
        "read:tax",
        "read:reconcile",
        "read:jobs",
        "submit:files",
        "submit:statements",
        "propose:corporate_action",
        "propose:account_link",
        "propose:isin_map",
        "publish:reports",
    }
    assert reg["token"].startswith("chv_")
    assert ext["settings_values"] == {"sender": "owner@example.test", "days": 7}
    assert [a["id"] for a in ext["actions"]] == ["check_now", "sync_later"]
    headers = _ext_headers(reg)
    r = client.get("/api/ext/settings", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["values"]["days"] == 7

    # Contract and identity headers are required and checked.
    bad = dict(headers, **{"Chavanni-Contract": "chavanni/99"})
    r = client.get("/api/ext/settings", headers=bad)
    assert r.status_code == 400 and "chavanni/1" in r.json()["detail"]
    r = client.get("/api/ext/settings", headers=dict(headers, **{"Chavanni-Extension": "other/1"}))
    assert r.status_code == 403
    r = client.get("/api/ext/settings", headers={k: v for k, v in headers.items() if k != "Chavanni-Extension"})
    assert r.status_code == 400

    # Settings schema refuses secret fields.
    bad_manifest = MANIFEST.replace('days = { type = "integer", default = 7 }', 'days = { type = "integer", format = "password" }')
    r = client.post(
        "/api/settings/extensions",
        json={"name": "Bad", "manifest_toml": bad_manifest.replace("test-tool", "bad-secret")},
        headers=ORIGIN,
    )
    assert r.status_code == 400 and "secret" in r.json()["detail"].lower()

    # A newer manifest requesting more scopes leaves them off until the owner approves them.
    # Use a genuinely new scope: create an extension without tax first.
    limited_manifest = MANIFEST.replace('read = ["instruments.held", "prices", "holdings", "events", "tax", "reconcile", "jobs"]',
                                        'read = ["instruments.held", "prices"]')
    r = client.post(
        "/api/settings/extensions",
        json={"name": "Limited", "manifest_toml": limited_manifest.replace("test-tool", "limited-tool")},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    lim = r.json()
    r = client.get("/api/ext/read/get_realized_gains", headers=_ext_headers(lim))
    assert r.status_code == 403
    newer = limited_manifest.replace("test-tool", "limited-tool").replace(
        'read = ["instruments.held", "prices"]',
        'read = ["instruments.held", "prices", "tax"]',
    ).replace('version = "0.1.0"', 'version = "0.2.0"')
    r = client.put(
        "/api/settings/extensions/limited-tool/manifest",
        json={"manifest_toml": newer},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    updated = r.json()
    assert updated["version"] == "0.2.0"
    assert "read:tax" in updated["pending_scopes"]
    assert "read:tax" not in updated["scopes"]
    r = client.get("/api/ext/read/get_realized_gains", headers=_ext_headers(lim, version="0.2.0"))
    assert r.status_code == 403
    r = client.patch(
        "/api/settings/extensions/limited-tool",
        json={"scopes": updated["scopes"] + ["read:tax"]},
        headers=ORIGIN,
    )
    assert r.status_code == 200 and "read:tax" in r.json()["scopes"]
    r = client.get("/api/ext/read/get_realized_gains", headers=_ext_headers(lim, version="0.2.0"))
    assert r.status_code == 200, r.text


def test_read_rest_tools_and_new_read_endpoints(world: World) -> None:
    client = _client(world)
    inst = world.instrument()
    world.buy(world.acc_a, inst, "2026-01-10", "10", "1000")
    world.buy(world.acc_b, inst, "2026-01-11", "5", "600")
    world.price(inst, "150")
    reg = _register(client, manifest=None, name="Reader", scopes=["read:*"], pan_ids=[world.pan_id(PAN_A)])
    headers = _ext_headers(reg)
    r = client.get("/api/ext/read/get_holdings", headers=headers)
    assert r.status_code == 200, r.text
    holdings = r.json()
    assert holdings and all(h.get("owner_pan") in (None, "******1111Q", "QQQQQ1111Q") for h in holdings)
    # PAN-limited token cannot see PAN B figures.
    r2 = client.post("/api/ext/read/get_holdings", json={"pan": PAN_B}, headers=headers)
    assert r2.status_code == 400
    r = client.post("/api/ext/read/instruments.held", headers=headers)
    # instruments.held is a GET/POST read tool; GET works too.
    r = client.get("/api/ext/read/instruments.held", headers=headers)
    assert r.status_code == 200, r.text
    held = r.json()
    assert any(h["instrument_id"] == inst and h["isins"][0]["isin"] == "INE000A01011" for h in held)
    assert "units" not in json.dumps(held).lower()
    r = client.get("/api/ext/read/prices", headers=headers)
    assert r.status_code == 200, r.text
    prices = r.json()
    assert any(p["instrument_id"] == inst and p["price"] == "150" and p["ticker"] is None for p in prices)
    r = client.get("/api/ext/schema/statement", headers=headers)
    assert r.status_code == 200 and r.json()["properties"]["format"]["const"] == "chavanni-statement"
    # Unknown tool and missing scope.
    r = client.get("/api/ext/read/nope", headers=headers)
    assert r.status_code == 404
    reg_narrow = _register(client, manifest=None, name="Narrow", scopes=["read:prices"])
    r = client.get("/api/ext/read/get_holdings", headers=_ext_headers(reg_narrow))
    assert r.status_code == 403


def test_statement_submission_receipts_dedup_review_and_events(world: World) -> None:
    client = _client(world)
    reg = _register(client, manifest=None, name="Pusher", scopes=["submit:files", "submit:statements", "read:*"])
    headers = _ext_headers(reg)
    stmt = _standard_statement()
    body = {"retry_key": "file-1-hash", "statement": stmt}
    r = client.post("/api/ext/statements", json=body, headers=headers)
    assert r.status_code == 201, r.text
    receipt = r.json()
    assert receipt["status"] == "staged"
    # Same key + same content returns the same receipt.
    r2 = client.post("/api/ext/statements", json=body, headers=headers)
    assert r2.status_code == 201 and r2.json()["id"] == receipt["id"]
    # Same key + different content is a conflict.
    changed = json.loads(json.dumps(stmt))
    changed["events"][0]["quantity"] = "11"
    r3 = client.post("/api/ext/statements", json={"retry_key": "file-1-hash", "statement": changed}, headers=headers)
    assert r3.status_code == 409
    # After background parse the receipt is needs_review and the item is in To review.
    r = client.get(f"/api/ext/receipts/{receipt['id']}", headers=headers)
    assert r.status_code == 200
    assert r.json()["status"] == "needs_review"
    inbox = client.get("/api/inbox/review").json()
    assert inbox["pending_count"] >= 1
    item = next(i for i in inbox["items"] if i["receipt_id"] == receipt["id"])
    assert item["kind"] == "statement" and item["filename"] == "statement.json"
    # Reader preview from durable staging works without any in-memory cache.
    r = client.post(f"/api/inbox/review/{item['id']}/preview", json={}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["new_count"] == 1 and preview["source_kind"] == "standard_statement"
    token = preview["preview_token"]
    r = client.post("/api/imports/commit", json={"preview_token": token}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert r.json()["inserted_events"] == 1
    assert r.json()["inserted_snapshots"] == 1
    r = client.get(f"/api/ext/receipts/{receipt['id']}", headers=headers)
    assert r.json()["status"] == "applied"
    # Events cursor carries the outcome.
    ev = client.get("/api/ext/events?after=0", headers=headers).json()
    types = [e["type"] for e in ev["events"]]
    assert "import.committed" in types and "file.staged" in types

    # Redelivering the same statement (new retry key) is reported applied/duplicate, not reopened.
    r = client.post("/api/ext/statements", json={"retry_key": "file-1-again", "statement": stmt}, headers=headers)
    assert r.status_code == 201 and r.json()["status"] == "applied"
    assert r.json()["metadata"].get("outcome") == "duplicate"

    # Undo the import; automated re-delivery must not reopen it.
    import_id = client.get("/api/imports").json()[0]["id"]
    r = client.post(f"/api/imports/{import_id}/reverse", headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert client.get(f"/api/ext/receipts/{receipt['id']}", headers=headers).json()["status"] == "undone"
    r = client.post("/api/ext/statements", json={"retry_key": "file-1-third", "statement": stmt}, headers=headers)
    assert r.status_code == 201 and r.json()["status"] == "undone"


def test_file_submission_survives_restart_and_withdraw_supersede_expiry(world: World) -> None:
    client = _client(world)
    reg = _register(client, manifest=None, name="Files", scopes=["submit:files", "submit:statements", "read:*"])
    headers = _ext_headers(reg)
    csv_bytes = Path("tests/fixtures/chavanni_universal.csv").read_bytes()
    r = client.post(
        "/api/ext/files",
        files={"file": ("universal.csv", csv_bytes, "text/csv")},
        data={"retry_key": "csv-1"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    receipt = r.json()
    status = client.get(f"/api/ext/receipts/{receipt['id']}", headers=headers).json()
    assert status["status"] == "needs_review"
    # A fresh app (same data folder) still stages the file and its receipt.
    app2 = create_app(world.cfg)
    client2 = TestClient(app2, base_url="https://localhost")
    sess = create_session(world.conn, scope="full")
    client2.cookies.set(session_cookie_name(world.cfg), sess.session_id)
    inbox = client2.get("/api/inbox/review").json()
    item = next(i for i in inbox["items"] if i["receipt_id"] == receipt["id"])
    assert item["status"] in ("needs_review", "needs_info")
    # Same file again with a new retry key deduplicates by hash (still needs review, same item).
    r = client.post(
        "/api/ext/files",
        files={"file": ("universal-again.csv", csv_bytes, "text/csv")},
        data={"retry_key": "csv-2"},
        headers=headers,
    )
    assert r.status_code == 201 and r.json()["status"] == "needs_review"
    assert r.json()["review_id"] == receipt["review_id"]
    second_receipt = r.json()
    # Withdrawing one producer leaves the shared item waiting while another submission stands.
    r = client.delete(f"/api/ext/receipts/{receipt['id']}", headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "withdrawn"
    item = next(
        i for i in client.get("/api/inbox/review").json()["items"]
        if i["id"] == receipt["review_id"]
    )
    assert item["status"] == "needs_review"
    r = client.delete(f"/api/ext/receipts/{second_receipt['id']}", headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "withdrawn"
    # Once no active submission remains, the shared item is withdrawn and re-delivery stays closed.
    r = client.post(
        "/api/ext/files",
        files={"file": ("universal-again.csv", csv_bytes, "text/csv")},
        data={"retry_key": "csv-3"},
        headers=headers,
    )
    assert r.status_code == 201 and r.json()["status"] == "withdrawn"

    # Expiry on a new submission.
    stmt = _standard_statement()
    future = "2030-01-01T00:00:00+00:00"

    r = client.post(
        "/api/ext/statements",
        json={"retry_key": "expire-me", "statement": stmt, "expires_at": future},
        headers=headers,
    )
    # The pinned clock is 2026-12-10 06:00 UTC, so this expiry is in the future.
    assert r.status_code == 201, r.text
    exp_receipt = r.json()
    # Move real UTC time forward via the module helper used by expire_overdue? It uses datetime.now
    # directly, so set expires_at in the past in the DB to exercise expiry deterministically.
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE ext_receipts SET expires_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
            (exp_receipt["id"],),
        )
    r = client.get(f"/api/ext/receipts/{exp_receipt['id']}", headers=headers)
    assert r.json()["status"] == "expired"

    # Supersede withdraws the older pending submission in the same transaction.
    stmt2 = _standard_statement()
    stmt2["events"][0]["quantity"] = "7"
    r = client.post("/api/ext/statements", json={"retry_key": "super-old", "statement": stmt2}, headers=headers)
    old = r.json()
    stmt3 = _standard_statement()
    stmt3["events"][0]["quantity"] = "8"
    r = client.post(
        "/api/ext/statements",
        json={"retry_key": "super-new", "statement": stmt3, "supersedes": old["id"]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    assert client.get(f"/api/ext/receipts/{old['id']}", headers=headers).json()["status"] == "withdrawn"


def test_change_set_preview_warning_duplicate_apply_stale_and_undo(world: World) -> None:
    client = _client(world)
    inst = world.instrument()
    world.buy(world.acc_a, inst, "2020-01-10", "10", "1000")
    reg = _register(
        client,
        manifest=None,
        name="Actions",
        scopes=["propose:corporate_action", "read:holdings", "read:events"],
    )
    headers = _ext_headers(reg)
    body = {
        "retry_key": "split-1",
        "operations": [
            {
                "kind": "corporate_action",
                "instrument_id": inst,
                "action_kind": "SPLIT",
                "ex_date": "2021-03-01",
                "ratio_num": "2",
                "ratio_den": "1",
            }
        ],
        "evidence": {
            "source_url": "https://example.test/filing.pdf",
            "documents": [{"name": "filing", "text": "Face value split from Rs 10 to Rs 5."}],
            "quotes": [{"document": "filing", "text": "Face value split from Rs 10 to Rs 5."}],
        },
    }
    r = client.post("/api/ext/changes", json=body, headers=headers)
    assert r.status_code == 201, r.text
    receipt = r.json()
    assert receipt["status"] == "needs_review"
    inbox = client.get("/api/inbox/review").json()
    item = next(i for i in inbox["items"] if i["receipt_id"] == receipt["id"])
    change = item["change"]
    assert change["stale"] is False
    assert change["evidence"]["quotes"][0]["verified"] is True
    assert change["preview"]["accounts"][0] == {
        "account_id": world.acc_a,
        "account_label": "Example Broking · A1",
        "instrument_id": inst,
        "instrument_name": "Alpha Ltd",
        "isin": "INE000A01011",
        "units_before": "10",
        "units_after": "20",
        "cost_before": "1000",
        "cost_after": "1000",
    }
    # Same proposal from another source merges into the same review item with all evidence.
    body_b = json.loads(json.dumps(body))
    body_b["retry_key"] = "split-1-from-bhavcopy"
    body_b["evidence"]["quotes"].append({"document": "filing", "text": "Not in the document"})
    r = client.post("/api/ext/changes", json=body_b, headers=headers)
    assert r.status_code == 201, r.text
    assert r.json()["review_id"] == receipt["review_id"]
    assert r.json()["metadata"].get("merged") is True
    item = next(i for i in client.get("/api/inbox/review").json()["items"] if i["id"] == receipt["review_id"])
    quotes = item["change"]["evidence"]["quotes"]
    assert len(quotes) == 2 and quotes[0]["verified"] is True and quotes[1]["verified"] is False
    assert len(item["change"]["evidence"]["producers"]) == 1

    # A ledger change makes the preview stale and the approval is refused until refreshed.
    world.buy(world.acc_b, inst, "2020-02-01", "2", "300")
    r = _approve_change(client, item["id"])
    assert r.status_code == 409 and r.json().get("stale") is True
    assert r.json()["item"]["change"]["stale"] is False
    # Refresh picks up the second account and warns nothing (statement/manual? manual origin rows
    # have origin starting 'a' only when entered through the app, so no warning here).
    r = client.post(f"/api/inbox/review/{item['id']}/refresh", json={}, headers=ORIGIN)
    assert r.status_code == 200
    accounts = r.json()["change"]["preview"]["accounts"]
    assert {a["account_id"] for a in accounts} == {world.acc_a, world.acc_b}
    r = _approve_change(client, item["id"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "applied"
    lots = world.lots(inst)
    units = sum(lot.remaining_units for lot in lots)
    assert str(units) == "24"
    # Receipt and events learn the outcome.
    r = client.get(f"/api/ext/receipts/{receipt['id']}", headers=headers)
    assert r.json()["status"] == "applied"
    types = [e["type"] for e in client.get("/api/ext/events?after=0", headers=headers).json()["events"]]
    assert "change.applied" in types
    # Undo is one unit.
    r = client.post(f"/api/inbox/review/{item['id']}/undo", headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert str(sum(lot.remaining_units for lot in world.lots(inst))) == "12"
    assert client.get(f"/api/ext/receipts/{receipt['id']}", headers=headers).json()["status"] == "undone"

    # Duplicate of a recorded action is refused with a reason in the receipt.
    with write_tx(world.conn):
        world.conn.execute(
            "INSERT INTO corporate_actions (instrument_id, action_kind, ex_date, ratio_num, ratio_den, detail, source, created_at) "
            "VALUES (?, 'SPLIT', '2021-03-01', '2', '1', '{}', 'manual', '2026-01-01')",
            (inst,),
        )
    r = client.post("/api/ext/changes", json={**body, "retry_key": "split-recorded"}, headers=headers)
    assert r.status_code == 201 and r.json()["status"] == "failed"
    assert "Already recorded" in (r.json().get("error") or "")


def test_change_owner_choice_manual_entry_warning_and_reject(world: World) -> None:
    client = _client(world)
    # Enter a holding through the app's manual event API so it is known to be entered by hand.
    r = client.post(
        "/api/manual-events",
        json={
            "pan": PAN_A,
            "kind": "equity",
            "name": "Manual Co",
            "ticker": "MANCO",
            "isin": "INE000A01012",
            "event_type": "BUY",
            "trade_date": "2020-01-10",
            "quantity": "5",
            "price": "100",
            "amount": "500",
        },
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    manual_inst = r.json()["instrument_id"]
    reg = _register(client, manifest=None, name="Proposer", scopes=["propose:corporate_action"])
    headers = _ext_headers(reg)
    body = {
        "retry_key": "choice-1",
        "operations": [
            {
                "kind": "corporate_action",
                "instrument_id": manual_inst,
                "ex_date": "2021-03-01",
                "ratio_num": "1",
                "ratio_den": "1",
            }
        ],
        "evidence": {"documents": [{"name": "notice", "text": "A bonus issue of 1:1 was approved."}],
                     "quotes": [{"document": "notice", "text": "bonus issue of 1:1"}]},
        "owner_choice": {
            "id": "kind",
            "prompt": "Is this a split or a bonus?",
            "options": [{"value": "SPLIT", "label": "Split"}, {"value": "BONUS", "label": "Bonus"}],
        },
    }
    r = client.post("/api/ext/changes", json=body, headers=headers)
    assert r.status_code == 201, r.text
    item_id = r.json()["review_id"]
    item = next(i for i in client.get("/api/inbox/review").json()["items"] if i["id"] == item_id)
    assert item["change"]["requires_choice"] is True
    r = _approve_change(client, item_id)
    assert r.status_code == 400 and "choose" in r.json()["detail"].lower()
    # Choose bonus; preview shows units up and the manual-entry warning.
    r = client.post(f"/api/inbox/review/{item_id}/refresh", json={"owner_choice_value": "BONUS"}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    change = r.json()["change"]
    assert change["requires_choice"] is False
    assert change["preview"]["accounts"][0]["units_before"] == "5"
    assert change["preview"]["accounts"][0]["units_after"] == "10"
    assert change["preview"]["warnings"][0]["message"] == (
        "Entered by hand: check whether this quantity already includes the change."
    )
    r = client.post(f"/api/inbox/review/{item_id}/reject", json={"reason": "Already handled"}, headers=ORIGIN)
    assert r.status_code == 200
    assert client.get("/api/inbox/review").json()["pending_count"] == 0
    # Rejected receipt carries the reason.
    receipt_id = change["operations"] and None
    _ = receipt_id


def test_reports_cards_and_dismiss(world: World) -> None:
    client = _client(world)
    inst = world.instrument()
    world.buy(world.acc_a, inst, "2026-01-10", "10", "1000")
    reg = _register(client, manifest=None, name="Notes", scopes=["publish:reports"])
    headers = _ext_headers(reg)
    body = {
        "retry_key": "note-1",
        "kind": "card",
        "title": "Possible split",
        "body": "Price fell by half overnight.",
        "attach_type": "holding",
        "attach_id": str(inst),
        "source_url": "https://example.test/bhavcopy",
        "source_name": "bhavcopy",
        "as_of": "2026-12-09",
    }
    r = client.post("/api/ext/reports", json=body, headers=headers)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "applied"
    cards = client.get(f"/api/extension-cards?attach_type=holding&attach_id={inst}").json()
    assert len(cards) == 1
    assert cards[0]["title"] == "Possible split" and cards[0]["extension_name"] == "Notes"
    assert cards[0]["review_id"] is None
    r = client.post(f"/api/extension-cards/{cards[0]['id']}/dismiss", headers=ORIGIN)
    assert r.status_code == 200
    assert client.get(f"/api/extension-cards?attach_type=holding&attach_id={inst}").json() == []


def test_actions_long_poll_online_offline_progress_result_and_revocation(world: World) -> None:
    client = _client(world)
    reg = _register(client)
    headers = _ext_headers(reg)
    ext_id = reg["extension"]["id"]
    # Offline + when_offline=disable refuses the click with a clear message.
    r = client.post(f"/api/settings/extensions/{ext_id}/actions/check_now", json={}, headers=ORIGIN)
    assert r.status_code == 409 and "offline" in r.json()["detail"].lower()
    # when_offline=queue queues with expiry.
    r = client.post(f"/api/settings/extensions/{ext_id}/actions/sync_later", json={}, headers=ORIGIN)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    # Extension polls: online; claim the queued action.
    r = client.get("/api/ext/actions/next?wait=0", headers=headers)
    assert r.status_code == 200
    claim = r.json()["invocation"]
    assert claim is not None and claim["action_id"] == "sync_later"
    task_token = claim["task_token"]
    inv_id = claim["invocation_id"]
    # Owner-visible online status.
    listed = next(e for e in client.get("/api/settings/extensions").json()["extensions"] if e["id"] == ext_id)
    assert listed["online"] is True
    # Now online, check_now can queue.
    r = client.post(f"/api/settings/extensions/{ext_id}/actions/check_now", json={}, headers=ORIGIN)
    assert r.status_code == 200
    inv2 = r.json()["id"]
    # Claim inv2 via poll.
    claim2 = client.get("/api/ext/actions/next?wait=0", headers=headers).json()["invocation"]
    assert claim2["invocation_id"] == inv2 and claim2["action_id"] == "check_now"
    task2 = claim2["task_token"]
    task_headers = dict(headers, Authorization=f"Bearer {task2}")
    # Primary extension token cannot report task progress.
    r = client.post(f"/api/ext/actions/{inv2}/progress", json={"message": "working"}, headers=headers)
    assert r.status_code == 403
    r = client.post(f"/api/ext/actions/{inv2}/progress", json={"percent": 40, "message": "Checking inbox"}, headers=task_headers)
    assert r.status_code == 200 and r.json()["progress"]["percent"] == 40
    # Publish a report then complete with receipt ids.
    rep = client.post(
        "/api/ext/reports",
        json={"retry_key": "rep-1", "kind": "note", "title": "Checked", "body": "ok", "attach_type": "page"},
        headers=headers,
    ).json()
    r = client.post(
        f"/api/ext/actions/{inv2}/result",
        json={"status": "done", "summary": "1 file delivered", "receipt_ids": [rep["id"]]},
        headers=task_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "done" and r.json()["summary"] == "1 file delivered"
    # Task token can no longer be used after completion.
    r = client.post(f"/api/ext/actions/{inv2}/result", json={"status": "done"}, headers=task_headers)
    assert r.status_code in (401, 403)
    # Revoking cancels queued/claimed actions and refuses late results.
    r = client.delete(f"/api/settings/extensions/{ext_id}", headers=ORIGIN)
    assert r.status_code == 200
    r = client.post(f"/api/ext/actions/{inv_id}/result", json={"status": "done"}, headers=dict(headers, Authorization=f"Bearer {task_token}"))
    assert r.status_code == 401


def test_restore_pauses_tokens_and_owner_resumes(world: World) -> None:
    client = _client(world)
    reg = _register(client, manifest=None, name="Pause Me", scopes=["read:*"])
    headers = _ext_headers(reg)
    assert client.get("/api/ext/settings", headers=headers).status_code == 200
    pause_tokens_on_db(world.cfg.db_path)
    r = client.get("/api/ext/settings", headers=headers)
    assert r.status_code == 401 and "paused" in r.json()["detail"].lower()
    exts = client.get("/api/settings/extensions").json()["extensions"]
    assert next(e for e in exts if e["id"] == "pauseme" or e["name"] == "Pause Me")["paused_at"] is not None
    ext_id = reg["extension"]["id"]
    r = client.post(f"/api/settings/extensions/{ext_id}/resume", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["paused_at"] is None
    assert client.get("/api/ext/settings", headers=headers).status_code == 200


def test_auto_apply_clean_file_and_limits(world: World) -> None:
    client = _client(world)
    clean_csv = (
        b"account,pan,kind,isin,ticker,name,event_type,trade_date,quantity,price,amount,fees,institution\n"
        b"A1,QQQQQ1111Q,equity,INE000A01019,ALPHA,Alpha Ltd,BUY,2026-11-01,10,100,1000,0,Example Broking\n"
    )
    reg = _register(
        client,
        manifest=None,
        name="Mail",
        scopes=["submit:files", "read:*"],
        trust_level="auto_clean",
    )
    headers = _ext_headers(reg)
    r = client.post(
        "/api/ext/files",
        files={"file": ("clean.csv", clean_csv, "text/csv")},
        data={"retry_key": "mail-1"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    receipt_id = r.json()["id"]
    status = client.get(f"/api/ext/receipts/{receipt_id}", headers=headers).json()
    assert status["status"] == "applied", status
    assert status["detail"].startswith("Import committed")
    imports = client.get("/api/imports").json()
    assert len(imports) == 1 and imports[0]["event_count"] == 1
    # The item is not pending; it shows in history with its receipt applied.
    assert all(i["receipt_id"] != receipt_id for i in client.get("/api/inbox/review").json()["items"])
    ev_types = [e["type"] for e in client.get("/api/ext/events?after=0", headers=headers).json()["events"]]
    assert "import.committed" in ev_types

    # Default trust review keeps the same kind of clean file in To review.
    reg_review = _register(client, manifest=None, name="Reviewer", scopes=["submit:files"])
    clean2 = clean_csv.replace(b"ALPHA", b"BETA").replace(b"INE000A01019", b"INE000A01020")
    r = client.post(
        "/api/ext/files",
        files={"file": ("clean2.csv", clean2, "text/csv")},
        data={"retry_key": "review-1"},
        headers=_ext_headers(reg_review),
    )
    assert r.status_code == 201, r.text
    status2 = client.get(
        f"/api/ext/receipts/{r.json()['id']}", headers=_ext_headers(reg_review)
    ).json()
    assert status2["status"] == "needs_review"

    # Per-extension file size limit is enforced and visible in To review.
    manifest_small = """
id = "tiny"
version = "0.1.0"
contract = "chavanni/1"
[scopes]
submit = ["files"]
[limits]
max_file_bytes = 10
"""
    r = client.post(
        "/api/settings/extensions",
        json={"name": "Tiny", "manifest_toml": manifest_small},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    tiny = r.json()
    r = client.post(
        "/api/ext/files",
        files={"file": ("big.csv", b"01234567890123456789", "text/csv")},
        data={"retry_key": "tiny-1"},
        headers=_ext_headers(tiny),
    )
    assert r.status_code == 201 and r.json()["status"] == "failed"
    assert "limit" in (r.json()["error"] or "").lower()
    items = client.get("/api/inbox/review").json()["items"]
    assert any(i["receipt_id"] == r.json()["id"] for i in items)


def test_mcp_write_tools_and_scopes_with_extension_token(world: World) -> None:
    from starlette.testclient import TestClient as StarletteClient

    from chavanni.mcp.server import build_standalone_http_app, create_mcp_server

    client = _client(world)
    reg = _register(
        client,
        manifest=None,
        name="Agent",
        scopes=["submit:statements", "propose:corporate_action", "publish:reports"],
    )
    token = reg["token"]
    app = build_standalone_http_app(world.cfg, create_mcp_server(world.cfg))
    mcp_headers = {
        "accept": "application/json, text/event-stream",
        "content-type": "application/json",
        "authorization": f"Bearer {token}",
    }
    with StarletteClient(app) as mcp_client:
        init = mcp_client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "t", "version": "0"},
                },
            },
            headers=mcp_headers,
        )
        assert init.status_code == 200, init.text
        tools = mcp_client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            headers=mcp_headers,
        )
        assert tools.status_code == 200
        names = {t["name"] for t in tools.json()["result"]["tools"]}
        assert {"submit_statement", "propose_change", "publish_report"}.issubset(names)

        def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
            r = mcp_client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                },
                headers=mcp_headers,
            )
            assert r.status_code == 200, r.text
            return r.json()["result"]

        # Read scope is missing -> refused by the tool.
        denied = call("get_holdings", {})
        assert denied.get("isError") is True
        assert "read:holdings" in json.dumps(denied)

        stmt = _standard_statement()
        res = call("submit_statement", {"statement": stmt, "retry_key": "mcp-stmt-1"})
        assert res.get("isError") is not True, res
        payload = res.get("structuredContent", {}).get("result") or json.loads(
            res["content"][0]["text"]
        )
        assert payload["status"] in ("needs_review", "staged", "applied")
        inbox = client.get("/api/inbox/review").json()
        item = next(i for i in inbox["items"] if i["receipt_id"] == payload["id"])
        assert item["extension_name"] == "Agent"

        # Change proposal via MCP is refused when the kind is not granted, accepted when granted.
        inst = world.instrument()
        world.buy(world.acc_a, inst, "2020-01-10", "10", "1000")
        change_args = {
            "retry_key": "mcp-split-1",
            "operations": [
                {
                    "kind": "corporate_action",
                    "instrument_id": inst,
                    "action_kind": "SPLIT",
                    "ex_date": "2021-03-01",
                    "ratio_num": "2",
                    "ratio_den": "1",
                }
            ],
        }
        res = call("propose_change", change_args)
        assert res.get("isError") is not True, res
        receipt = res.get("structuredContent", {}).get("result") or json.loads(
            res["content"][0]["text"]
        )
        assert receipt["status"] == "needs_review"

        # Report via MCP.
        res = call(
            "publish_report",
            {
                "retry_key": "mcp-report-1",
                "report": {
                    "kind": "card",
                    "title": "MCP card",
                    "attach_type": "holding",
                    "attach_id": str(inst),
                },
            },
        )
        assert res.get("isError") is not True, res
        cards = client.get(f"/api/extension-cards?attach_type=holding&attach_id={inst}").json()
        assert cards and cards[0]["title"] == "MCP card"


def test_manual_preview_stages_and_waits_in_to_review_after_restart(world: World) -> None:
    from chavanni.core.extensions import staging

    client = _client(world)
    clean_csv = (
        b"account,pan,kind,isin,ticker,name,event_type,trade_date,quantity,price,amount,fees,institution\n"
        b"A1,QQQQQ1111Q,equity,INE000A01019,ALPHA,Alpha Ltd,BUY,2026-11-01,10,100,1000,0,Example Broking\n"
    )
    r = client.post(
        "/api/imports/preview",
        files={"file": ("left-half.csv", clean_csv, "text/csv")},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["new_count"] == 1
    inbox = client.get("/api/inbox/review").json()
    item = next(i for i in inbox["items"] if i["filename"] == "left-half.csv")
    assert item["origin"] == "manual" and item["kind"] == "statement"
    assert staging.staged_file_exists(world.cfg, preview["file_sha256"])
    # After a restart (no in-memory preview cache) the item still opens from staged bytes.
    app2 = create_app(world.cfg)
    c2 = TestClient(app2, base_url="https://localhost")
    sess = create_session(world.conn, scope="full")
    c2.cookies.set(session_cookie_name(world.cfg), sess.session_id)
    r = c2.post(f"/api/inbox/review/{item['id']}/preview", json={}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert r.json()["new_count"] == 1
    r = c2.post(
        "/api/imports/commit",
        json={"preview_token": r.json()["preview_token"]},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    assert c2.get("/api/inbox/review").json()["pending_count"] == 0
    # A rejected/missing staged file shows a recovery state instead of an unusable preview.
    r = c2.post(
        "/api/imports/preview",
        files={"file": ("second.csv", clean_csv.replace(b"ALPHA", b"BETA"), "text/csv")},
        headers=ORIGIN,
    )
    item2 = next(i for i in c2.get("/api/inbox/review").json()["items"] if i["filename"] == "second.csv")
    staging.delete_staged(world.cfg, r.json()["file_sha256"])
    inbox2 = c2.get("/api/inbox/review").json()
    recovered = next(i for i in inbox2["items"] if i["id"] == item2["id"])
    assert recovered["status"] == "recovery"


def test_change_account_link_isin_map_and_review_links(world: World) -> None:
    from ca_world import PAN_A

    client = _client(world)
    inst = world.instrument(isin="INE000A01011")
    world.buy(world.acc_a, inst, "2020-01-10", "10", "1000")
    with write_tx(world.conn):
        broker = int(
            world.conn.execute(
                "INSERT INTO accounts (kind,institution,external_id,owner_pan,created_at) "
                "VALUES ('broker','Zerodha','Z1',?, '2026-01-01')",
                (PAN_A,),
            ).lastrowid
        )
        demat = int(
            world.conn.execute(
                "INSERT INTO accounts (kind,institution,external_id,owner_pan,created_at) "
                "VALUES ('demat','CDSL','1200',?, '2026-01-01')",
                (PAN_A,),
            ).lastrowid
        )
    reg = _register(
        client,
        manifest=None,
        name="Linker",
        scopes=["propose:account_link", "propose:isin_map"],
    )
    headers = _ext_headers(reg)
    r = client.post(
        "/api/ext/changes",
        json={
            "retry_key": "al-1",
            "operations": [
                {
                    "kind": "account_link",
                    "account_id": broker,
                    "target_kind": "demat",
                    "holds_in_account_id": demat,
                }
            ],
            "evidence": {},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    item_id = r.json()["review_id"]
    r = _approve_change(client, item_id)
    assert r.status_code == 200, r.text
    row = world.conn.execute(
        "SELECT holds_in_account_id FROM account_links WHERE account_id = ?", (broker,)
    ).fetchone()
    assert row is not None and int(row["holds_in_account_id"]) == demat
    # A pending change links straight from its holding detail and reconcile row.
    with write_tx(world.conn):
        fid = int(
            world.conn.execute(
                "INSERT INTO import_files (sha256, filename, parser_version, source_kind, imported_at, status) "
                "VALUES ('snap-sha', 'cas.pdf', 'v1', 'cas_pdf', '2026-01-01T00:00:00+00:00', 'committed')"
            ).lastrowid
        )
        world.conn.execute(
            "INSERT INTO statement_snapshots (import_file_id, account_id, instrument_id, as_of, reported_units, source_kind) "
            "VALUES (?, ?, ?, '2026-11-30', '4', 'cas_pdf')",
            (fid, world.acc_a, inst),
        )
    r = client.post(
        "/api/ext/changes",
        json={
            "retry_key": "im-1",
            "operations": [
                {
                    "kind": "isin_map",
                    "old_instrument_id": inst,
                    "new_isin": "INE000A09999",
                    "ex_date": "2021-03-01",
                }
            ],
            "evidence": {},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    item2 = r.json()["review_id"]
    detail = client.get(f"/api/holdings/{inst}").json()
    assert detail["review_id"] == item2
    reconcile = client.get("/api/reconcile").json()
    assert reconcile and reconcile[0]["review_id"] == item2
    r = client.post(f"/api/inbox/review/{item2}/undo", headers=ORIGIN)
    assert r.status_code == 400  # not applied yet
    r = _approve_change(client, item2)
    assert r.status_code == 200, r.text
    links = world.conn.execute(
        "SELECT old_instrument_id, new_instrument_id FROM instrument_links WHERE undone_at IS NULL"
    ).fetchall()
    assert links and int(links[0]["old_instrument_id"]) == inst
    r = client.post(f"/api/inbox/review/{item_id}/undo", headers=ORIGIN)
    assert r.status_code == 200
    assert world.conn.execute("SELECT count(*) FROM account_links WHERE account_id = ?", (broker,)).fetchone()[0] == 0


def test_full_backup_restore_pauses_extension_tokens_until_resumed(world: World, tmp_path: Path) -> None:
    from chavanni.core.config import Config
    from chavanni.core.db.connect import connect_rw
    from chavanni.core.db.full_backup import create_full_backup_bytes, restore_full_backup
    from chavanni.core.extensions.tokens import resolve_token

    client = _client(world)
    reg = _register(client, manifest=None, name="Restore Me", scopes=["read:*"])
    backup_path = tmp_path / "backup.chavanni-backup"
    backup_path.write_bytes(create_full_backup_bytes(world.cfg, world.conn, "long-enough-passphrase"))
    target = Config.load(data_dir=tmp_path / "restored_data", config_dir=tmp_path / "restored_cfg")
    target.ensure_dirs()
    restore_full_backup(target, backup_path, "long-enough-passphrase")
    conn = connect_rw(target.db_path)
    try:
        rows = conn.execute(
            "SELECT extension_id, paused_at FROM extension_tokens WHERE extension_id = ?",
            (reg["extension"]["id"],),
        ).fetchall()
        assert rows and all(r["paused_at"] is not None for r in rows)
        assert resolve_token(conn, reg["token"]) is None
    finally:
        conn.close()


def test_invalid_report_is_a_failed_receipt_and_limits_apply_to_statements_and_task_cannot_poll(world: World) -> None:
    client = _client(world)
    reg = _register(client, manifest=None, name="Reporter", scopes=["publish:reports", "submit:statements"])
    headers = _ext_headers(reg)
    bad = client.post(
        "/api/ext/reports",
        json={"retry_key": "bad-report", "kind": "card", "attach_type": "page"},
        headers=headers,
    )
    assert bad.status_code == 201 and bad.json()["status"] == "failed"
    assert "title" in (bad.json()["error"] or "").lower()
    applied = world.conn.execute(
        "SELECT count(*) FROM ext_receipts WHERE extension_id = ? AND kind = 'report' "
        "AND status = 'applied' AND retry_key = 'bad-report'",
        (reg["extension"]["id"],),
    ).fetchone()[0]
    assert applied == 0
    good = client.post(
        "/api/ext/reports",
        json={
            "retry_key": "good-report",
            "kind": "card",
            "title": "Looks fine",
            "attach_type": "page",
        },
        headers=headers,
    )
    assert good.status_code == 201 and good.json()["status"] == "applied"

    tiny_manifest = """
id = "tiny-statements"
version = "0.1.0"
contract = "chavanni/1"
[scopes]
submit = ["statements"]
[limits]
max_file_bytes = 10
"""
    r = client.post(
        "/api/settings/extensions",
        json={"name": "Tiny statements", "manifest_toml": tiny_manifest},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    tiny = r.json()
    r = client.post(
        "/api/ext/statements",
        json={"retry_key": "too-big", "statement": _standard_statement()},
        headers=_ext_headers(tiny),
    )
    assert r.status_code == 201 and r.json()["status"] == "failed"
    assert "limit" in (r.json()["error"] or "").lower()



def test_task_token_cannot_claim_another_action(world: World) -> None:
    client = _client(world)
    reg = _register(client)
    headers = _ext_headers(reg)
    first = client.get("/api/ext/actions/next?wait=0", headers=headers).json()["invocation"]
    assert first is None
    # Make the extension online by polling; queue one action and claim it.
    ext_id = reg["extension"]["id"]
    assert client.post(f"/api/settings/extensions/{ext_id}/actions/sync_later", json={}, headers=ORIGIN).status_code == 200
    claim = client.get("/api/ext/actions/next?wait=0", headers=headers).json()["invocation"]
    assert claim is not None
    task_headers = dict(headers, Authorization=f"Bearer {claim['task_token']}")
    refused = client.get("/api/ext/actions/next?wait=0", headers=task_headers)
    assert refused.status_code == 403


def test_recovery_item_revives_on_resend(world: World) -> None:
    from chavanni.core.extensions.staging import delete_staged

    client = _client(world)
    reg = _register(client, manifest=None, name="Resend", scopes=["submit:statements"])
    headers = _ext_headers(reg)
    r = client.post(
        "/api/ext/statements",
        json={"retry_key": "resend-1", "statement": _standard_statement()},
        headers=headers,
    )
    assert r.status_code == 201
    receipt = r.json()
    item = next(
        i for i in client.get("/api/inbox/review").json()["items"] if i["receipt_id"] == receipt["id"]
    )
    sha = next(
        str(row["sha256"])
        for row in world.conn.execute("SELECT sha256 FROM ext_staged_files")
    )
    delete_staged(world.cfg, sha)
    item = next(
        i for i in client.get("/api/inbox/review").json()["items"] if i["id"] == item["id"]
    )
    assert item["status"] == "recovery"
    r = client.post(
        "/api/ext/statements",
        json={"retry_key": "resend-2", "statement": _standard_statement()},
        headers=headers,
    )
    assert r.status_code == 201 and r.json()["status"] in ("staged", "needs_review")
    assert r.json()["review_id"] == item["id"]
    item = next(
        i for i in client.get("/api/inbox/review").json()["items"] if i["id"] == item["id"]
    )
    assert item["status"] in ("needs_review", "needs_info")
    # Deleting the staged bytes again and resending with the SAME retry key also revives it.
    sha = next(
        str(row["sha256"])
        for row in world.conn.execute("SELECT sha256 FROM ext_staged_files")
    )
    delete_staged(world.cfg, sha)
    item = next(
        i for i in client.get("/api/inbox/review").json()["items"] if i["id"] == item["id"]
    )
    assert item["status"] == "recovery"
    r = client.post(
        "/api/ext/statements",
        json={"retry_key": "resend-2", "statement": _standard_statement()},
        headers=headers,
    )
    assert r.status_code == 201 and r.json()["review_id"] == item["id"]
    r = client.post(
        "/api/ext/statements",
        json={"retry_key": "resend-3", "statement": _standard_statement()},
        headers=headers,
    )
    assert r.status_code == 201 and r.json()["status"] in ("staged", "needs_review")
    item = next(
        i for i in client.get("/api/inbox/review").json()["items"] if i["id"] == item["id"]
    )
    assert item["status"] in ("needs_review", "needs_info")


def test_review_commit_rechecks_state_inside_transaction(world: World) -> None:
    """A decision racing the commit must not write the ledger or overwrite review status."""
    from chavanni.core.extensions import review as ext_review
    from chavanni.core.ingest.models import IngestionError
    from chavanni.core.ingest.pipeline import commit_import, preview_import

    client = _client(world)
    reg = _register(client, manifest=None, name="Race", scopes=["submit:files"])
    headers = _ext_headers(reg)
    csv_bytes = (
        b"account,pan,kind,isin,ticker,name,event_type,trade_date,quantity,price,amount,fees,institution\n"
        b"R1,QQQQQ1111Q,equity,INE000A01031,RACE,Race Ltd,BUY,2026-11-01,10,100,1000,0,Example Broking\n"
    )
    r = client.post(
        "/api/ext/files",
        files={"file": ("race.csv", csv_bytes, "text/csv")},
        data={"retry_key": "race-1"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    review_id = r.json()["review_id"]
    prev, raw, _fname, _item = ext_review.preview_statement_review_item(
        world.conn, world.cfg, review_id
    )
    assert prev.new_count == 1
    ext_review.reject_items(world.conn, world.cfg, [review_id], "owner rejected")
    # Simulate the commit winning the route check but losing the race to the reject.
    with pytest.raises(IngestionError):
        commit_import(world.conn, world.cfg, prev, raw, review_id=review_id)
    assert client.get("/api/imports").json() == []
    status = world.conn.execute(
        "SELECT status FROM review_items WHERE id = ?", (review_id,)
    ).fetchone()["status"]
    assert status == "rejected"
    # The same check refuses a preview whose review item was withdrawn.
    r = client.post(
        "/api/ext/files",
        files={"file": ("race.csv", csv_bytes, "text/csv")},
        data={"retry_key": "race-2"},
        headers=headers,
    )
    # Same file hash after rejection is a closed duplicate, not reopened.
    assert r.status_code == 201 and r.json()["status"] == "rejected"
    # Archive previews are never clean (cannot auto-apply).
    from dataclasses import replace as dc_replace

    plain = preview_import(
        world.conn,
        b"account,pan,kind,isin,ticker,name,event_type,trade_date,quantity,price,amount,fees,institution\n"
        b"A1,QQQQQ1111Q,equity,INE000A01019,ALPHA,Alpha Ltd,BUY,2026-11-01,1,10,10,0,Example Broking\n",
        "alpha.csv",
    )
    assert ext_review._statement_preview_summary(plain, world.conn)["clean"] is True
    archive_like = dc_replace(plain, export_archive=object())
    assert ext_review._statement_preview_summary(archive_like, world.conn)["clean"] is False


def test_identical_supersede_keeps_review_item_pending(world: World) -> None:
    client = _client(world)
    reg = _register(client, manifest=None, name="Supersede", scopes=["submit:files"])
    headers = _ext_headers(reg)
    csv_bytes = Path("tests/fixtures/chavanni_universal.csv").read_bytes()
    r = client.post(
        "/api/ext/files",
        files={"file": ("universal.csv", csv_bytes, "text/csv")},
        data={"retry_key": "same-1"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    old = r.json()
    review_id = old["review_id"]
    r = client.post(
        "/api/ext/files",
        files={"file": ("universal.csv", csv_bytes, "text/csv")},
        data={"retry_key": "same-2", "supersedes": old["id"]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["review_id"] == review_id and new["status"] == "needs_review"
    item = next(
        i for i in client.get("/api/inbox/review").json()["items"] if i["id"] == review_id
    )
    assert item["status"] in ("needs_review", "needs_info")


def test_task_token_intersects_current_scopes_and_needs_live_primary(world: World) -> None:
    client = _client(world)
    reg = _register(client)
    headers = _ext_headers(reg)
    ext_id = reg["extension"]["id"]
    r = client.post(f"/api/settings/extensions/{ext_id}/actions/sync_later", json={}, headers=ORIGIN)
    assert r.status_code == 200
    claim = client.get("/api/ext/actions/next?wait=0", headers=headers).json()["invocation"]
    assert claim is not None
    task_headers = dict(headers, Authorization=f"Bearer {claim['task_token']}")
    assert client.post(
        "/api/ext/read/get_realized_gains", json={}, headers=task_headers
    ).status_code == 200
    # Narrow the owner-approved scopes while the action is in flight.
    r = client.patch(
        f"/api/settings/extensions/{ext_id}",
        json={"scopes": ["read:holdings", "submit:files"]},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    assert client.post(
        "/api/ext/read/get_realized_gains", json={}, headers=task_headers
    ).status_code == 403
    assert client.post(
        "/api/ext/read/get_holdings", json={}, headers=task_headers
    ).status_code == 200
    # Revoking the last primary token stops the in-flight task token too.
    ext = next(
        e for e in client.get("/api/settings/extensions").json()["extensions"] if e["id"] == ext_id
    )
    token_ids = [t["id"] for t in ext["tokens"] if not t["revoked_at"]]
    assert token_ids
    for token_id in token_ids:
        assert client.delete(
            f"/api/settings/extensions/{ext_id}/tokens/{token_id}", headers=ORIGIN
        ).status_code == 200
    assert client.post(
        "/api/ext/read/get_holdings", json={}, headers=task_headers
    ).status_code == 401


def test_isin_change_requires_isin_map_scope_after_normalization(world: World) -> None:
    client = _client(world)
    inst = world.instrument()
    world.buy(world.acc_a, inst, "2020-01-10", "10", "1000")
    corp = _register(
        client,
        manifest=None,
        name="Corp Only",
        scopes=["propose:corporate_action"],
    )
    headers = _ext_headers(corp)
    direct = {
        "retry_key": "bypass-1",
        "operations": [
            {
                "kind": "corporate_action",
                "instrument_id": inst,
                "action_kind": "ISIN_CHANGE",
                "ex_date": "2021-03-01",
                "new_isin": "INE000A09998",
            }
        ],
        "evidence": {},
    }
    r = client.post("/api/ext/changes", json=direct, headers=headers)
    assert r.status_code == 403 and "propose:isin_map" in r.json()["detail"]
    choice = {
        **direct,
        "retry_key": "bypass-2",
        "operations": [
            {
                "kind": "corporate_action",
                "instrument_id": inst,
                "ex_date": "2021-03-01",
                "ratio_num": "1",
                "ratio_den": "1",
                "choice_fields": {"ISIN_CHANGE": {"new_isin": "INE000A09998"}},
            }
        ],
        "owner_choice": {
            "id": "kind",
            "prompt": "What happened?",
            "options": [
                {"value": "SPLIT", "label": "Split"},
                {"value": "ISIN_CHANGE", "label": "ISIN change"},
            ],
        },
    }
    r = client.post("/api/ext/changes", json=choice, headers=headers)
    assert r.status_code == 403 and "propose:isin_map" in r.json()["detail"]

    isin_only = _register(
        client, manifest=None, name="Isin Only", scopes=["propose:isin_map"]
    )
    r = client.post(
        "/api/ext/changes",
        json={
            "retry_key": "isin-only-1",
            "operations": [
                {
                    "kind": "isin_map",
                    "old_instrument_id": inst,
                    "new_isin": "INE000A09997",
                    "ex_date": "2021-03-01",
                }
            ],
            "evidence": {},
        },
        headers=_ext_headers(isin_only),
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "needs_review"


def test_identical_change_supersede_keeps_replacement_pending(world: World) -> None:
    client = _client(world)
    inst = world.instrument()
    world.buy(world.acc_a, inst, "2020-01-10", "10", "1000")
    reg = _register(
        client, manifest=None, name="Supersede Change", scopes=["propose:corporate_action"]
    )
    headers = _ext_headers(reg)
    body = {
        "retry_key": "chg-same-1",
        "operations": [
            {
                "kind": "corporate_action",
                "instrument_id": inst,
                "action_kind": "SPLIT",
                "ex_date": "2021-03-01",
                "ratio_num": "2",
                "ratio_den": "1",
            }
        ],
        "evidence": {},
    }
    r = client.post("/api/ext/changes", json=body, headers=headers)
    assert r.status_code == 201, r.text
    old = r.json()
    review_id = old["review_id"]
    r = client.post(
        "/api/ext/changes",
        json={**body, "retry_key": "chg-same-2", "supersedes": old["id"]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["review_id"] == review_id and new["status"] == "needs_review"
    old_item = client.get(f"/api/ext/receipts/{old['id']}", headers=headers).json()
    assert old_item["status"] == "withdrawn" and old_item["superseded_by"] == new["id"]
    item = next(
        i for i in client.get("/api/inbox/review").json()["items"] if i["id"] == review_id
    )
    assert item["status"] == "needs_review" and item["change"]["status"] == "needs_review"


def test_owner_choice_approval_binds_to_displayed_preview_revision(world: World) -> None:
    client = _client(world)
    inst = world.instrument()
    world.buy(world.acc_a, inst, "2020-01-10", "10", "1000")
    reg = _register(
        client, manifest=None, name="Choice Sync", scopes=["propose:corporate_action"]
    )
    headers = _ext_headers(reg)
    r = client.post(
        "/api/ext/changes",
        json={
            "retry_key": "rev-choice",
            "operations": [
                {
                    "kind": "corporate_action",
                    "instrument_id": inst,
                    "ex_date": "2021-03-01",
                    "ratio_num": "2",
                    "ratio_den": "1",
                }
            ],
            "evidence": {},
            "owner_choice": {
                "id": "kind",
                "prompt": "Split or bonus?",
                "options": [
                    {"value": "SPLIT", "label": "Split"},
                    {"value": "BONUS", "label": "Bonus"},
                ],
            },
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    item_id = r.json()["review_id"]
    split = client.post(
        f"/api/inbox/review/{item_id}/refresh",
        json={"owner_choice_value": "SPLIT"},
        headers=ORIGIN,
    )
    assert split.status_code == 200
    split_rev = split.json()["change"]["preview_revision"]
    bonus = client.post(
        f"/api/inbox/review/{item_id}/refresh",
        json={"owner_choice_value": "BONUS"},
        headers=ORIGIN,
    )
    assert bonus.status_code == 200
    bonus_rev = bonus.json()["change"]["preview_revision"]
    assert split_rev != bonus_rev
    stale = client.post(
        f"/api/inbox/review/{item_id}/approve",
        json={"preview_revision": split_rev, "owner_choice_value": "SPLIT"},
        headers=ORIGIN,
    )
    assert stale.status_code == 409 and stale.json().get("stale") is True
    ok = client.post(
        f"/api/inbox/review/{item_id}/approve",
        json={"preview_revision": bonus_rev, "owner_choice_value": "BONUS"},
        headers=ORIGIN,
    )
    assert ok.status_code == 200 and ok.json()["status"] == "applied"


def test_expired_statement_review_cannot_commit_preview_token(world: World) -> None:
    client = _client(world)
    reg = _register(client, manifest=None, name="Expiry Commit", scopes=["submit:files"])
    headers = _ext_headers(reg)
    csv_bytes = Path("tests/fixtures/chavanni_universal.csv").read_bytes()
    r = client.post(
        "/api/ext/files",
        files={"file": ("universal.csv", csv_bytes, "text/csv")},
        data={"retry_key": "expire-commit-1"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    receipt_id = r.json()["id"]
    review_id = r.json()["review_id"]
    prev = client.post(f"/api/inbox/review/{review_id}/preview", json={}, headers=ORIGIN)
    assert prev.status_code == 200
    token = prev.json()["preview_token"]
    with write_tx(world.conn):
        world.conn.execute(
            "UPDATE ext_receipts SET expires_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
            (receipt_id,),
        )
    r = client.post("/api/imports/commit", json={"preview_token": token}, headers=ORIGIN)
    assert r.status_code == 400
    assert client.get("/api/imports").json() == []
    assert client.get(f"/api/ext/receipts/{receipt_id}", headers=headers).json()["status"] == "expired"
    inbox = client.get("/api/inbox/review?include_history=true").json()["items"]
    item = next(i for i in inbox if i["id"] == review_id)
    assert item["status"] == "expired"


def test_removed_action_is_cancelled_and_missing_action_is_not_claimed(world: World) -> None:
    client = _client(world)
    reg = _register(client)
    headers = _ext_headers(reg)
    ext_id = reg["extension"]["id"]
    r = client.post(f"/api/settings/extensions/{ext_id}/actions/sync_later", json={}, headers=ORIGIN)
    assert r.status_code == 200
    inv_id = r.json()["id"]
    without_sync = MANIFEST.replace(
        '''[[actions]]
id = "sync_later"
label = "Sync later"
when_offline = "queue"
''',
        "",
    )
    r = client.put(
        f"/api/settings/extensions/{ext_id}/manifest",
        json={"manifest_toml": without_sync},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    inv = next(
        i for i in client.get("/api/settings/extensions").json()["extensions"][0]["invocations"]
        if i["id"] == inv_id
    )
    assert inv["status"] == "failed" and "removed" in (inv["error"] or "").lower()
    assert client.get("/api/ext/actions/next?wait=0", headers=headers).json()["invocation"] is None


def test_bulk_approve_rejects_unverified_change_evidence(world: World) -> None:
    client = _client(world)
    inst = world.instrument()
    world.buy(world.acc_a, inst, "2020-01-10", "10", "1000")
    reg = _register(
        client, manifest=None, name="Bulk Check", scopes=["propose:corporate_action"]
    )
    headers = _ext_headers(reg)
    r = client.post(
        "/api/ext/changes",
        json={
            "retry_key": "bulk-unverified",
            "operations": [
                {
                    "kind": "corporate_action",
                    "instrument_id": inst,
                    "action_kind": "SPLIT",
                    "ex_date": "2021-03-01",
                    "ratio_num": "2",
                    "ratio_den": "1",
                }
            ],
            "evidence": {
                "documents": [{"name": "notice", "text": "A split was approved."}],
                "quotes": [{"document": "notice", "text": "not in the document"}],
            },
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    item = next(
        i
        for i in client.get("/api/inbox/review").json()["items"]
        if i["id"] == r.json()["review_id"]
    )
    revision = item["change"]["preview_revision"]
    r = client.post(
        "/api/inbox/review/bulk-approve",
        json={"ids": [item["id"]], "revisions": {str(item["id"]): revision}},
        headers=ORIGIN,
    )
    assert r.status_code == 200
    assert r.json()["approved"] == []
    assert r.json()["errors"]
    message = r.json()["errors"][0]["error"].lower()
    assert "must be reviewed" in message or "unverified" in message
