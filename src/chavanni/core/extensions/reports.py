"""Rendered extension cards, tables and notes (#204/#2 Door 4)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

from chavanni.core.db.connect import write_tx
from chavanni.core.extensions.tokens import emit_event

ATTACH_TYPES = ("holding", "account", "page", "reconcile")
REPORT_KINDS = ("card", "table", "note")


class ReportError(ValueError):
    """Invalid report payload."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _dict_row(row: sqlite3.Row) -> dict[str, Any]:
    try:
        payload = json.loads(str(row["payload"] or "{}"))
    except (TypeError, ValueError):
        payload = {}
    return {
        "id": int(row["id"]),
        "extension_id": row["extension_id"],
        "receipt_id": row["receipt_id"],
        "kind": row["kind"],
        "title": row["title"],
        "body": row["body"],
        "payload": payload if isinstance(payload, dict) else {},
        "attach_type": row["attach_type"],
        "attach_id": row["attach_id"],
        "source_url": row["source_url"],
        "source_name": row["source_name"],
        "as_of": row["as_of"],
        "expires_at": row["expires_at"],
        "link_receipt_id": row["link_receipt_id"],
        "created_at": row["created_at"],
        "dismissed_at": row["dismissed_at"],
    }


def create_report(
    conn: sqlite3.Connection,
    *,
    extension_id: str,
    receipt_id: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    kind = str(body.get("kind") or "card").strip().lower()
    if kind not in REPORT_KINDS:
        raise ReportError("report kind must be card, table or note.")
    title = " ".join(str(body.get("title") or "").split())[:200]
    if not title:
        raise ReportError("A report needs a title.")
    attach_type = str(body.get("attach_type") or body.get("attach") or "page").strip().lower()
    if attach_type not in ATTACH_TYPES:
        raise ReportError("attach_type must be holding, account, page or reconcile.")
    attach_id = body.get("attach_id")
    if attach_type in ("holding", "account") and attach_id is None:
        raise ReportError(f"A {attach_type} card needs attach_id.")
    if attach_id is not None:
        attach_id = str(attach_id)
    payload = body.get("table") if kind == "table" else body.get("payload")
    if payload is None and kind == "table":
        payload = {"columns": body.get("columns") or [], "rows": body.get("rows") or []}
    if payload is not None and not isinstance(payload, dict):
        raise ReportError("table/report payload must be an object.")
    expires_at = body.get("expires_at")
    if expires_at is not None:
        try:
            parsed = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ReportError("expires_at must be an ISO timestamp.") from exc
        if parsed.tzinfo is None:
            raise ReportError("expires_at must include a timezone.")
        expires_at = parsed.astimezone(UTC).isoformat()
    link_receipt = body.get("link_receipt_id")
    if link_receipt is not None:
        link_receipt = str(link_receipt)
    now = _now()
    with write_tx(conn):
        cur = conn.execute(
            """
            INSERT INTO ext_reports (
                extension_id, receipt_id, kind, title, body, payload, attach_type, attach_id,
                source_url, source_name, as_of, expires_at, link_receipt_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                extension_id,
                receipt_id,
                kind,
                title,
                str(body.get("body") or "")[:4000] or None,
                json.dumps(payload or {}, sort_keys=True),
                attach_type,
                attach_id,
                str(body.get("source_url") or "")[:500] or None,
                str(body.get("source_name") or body.get("source") or "")[:200] or None,
                str(body.get("as_of") or "")[:40] or None,
                expires_at,
                link_receipt,
                now,
            ),
        )
        rid = int(cur.lastrowid)
    emit_event(
        conn,
        "report.published",
        extension_id=extension_id,
        payload={"report_id": rid, "attach_type": attach_type},
    )
    row = conn.execute("SELECT * FROM ext_reports WHERE id = ?", (rid,)).fetchone()
    return _dict_row(row)


def list_reports(
    conn: sqlite3.Connection,
    *,
    attach_type: str | None = None,
    attach_id: str | int | None = None,
    include_dismissed: bool = False,
) -> list[dict[str, Any]]:
    now = _now()
    clauses = ["(expires_at IS NULL OR expires_at > ?)"]
    params: list[object] = [now]
    if not include_dismissed:
        clauses.append("dismissed_at IS NULL")
    if attach_type:
        clauses.append("attach_type = ?")
        params.append(attach_type)
    if attach_id is not None:
        clauses.append("attach_id = ?")
        params.append(str(attach_id))
    rows = conn.execute(
        "SELECT * FROM ext_reports WHERE " + " AND ".join(clauses) + " ORDER BY id DESC",  # noqa: S608
        params,
    ).fetchall()
    return [_dict_row(r) for r in rows]


def dismiss_report(conn: sqlite3.Connection, report_id: int) -> bool:
    now = _now()
    with write_tx(conn):
        cur = conn.execute(
            "UPDATE ext_reports SET dismissed_at = ? WHERE id = ? AND dismissed_at IS NULL",
            (now, report_id),
        )
    return cur.rowcount > 0


def report_for_extension(conn: sqlite3.Connection, report_id: int, extension_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM ext_reports WHERE id = ? AND extension_id = ?", (report_id, extension_id)
    ).fetchone()
