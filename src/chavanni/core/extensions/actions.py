"""Pull-based extension actions: long polling, claims, progress, results (#204/#2)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from chavanni.core.db.connect import write_tx
from chavanni.core.extensions.tokens import (
    ExtensionIdentity,
    create_task_token,
    emit_event,
    get_extension,
    intersect_scopes,
    loads,
)

ONLINE_WINDOW_SECONDS = 60
QUEUE_TTL_SECONDS = 10 * 60
CLAIM_TIMEOUT_SECONDS = 5 * 60


class ActionError(ValueError):
    """An action invocation that cannot be accepted."""


def _now_dt() -> datetime:
    return datetime.now(UTC)


def _now() -> str:
    return _now_dt().isoformat()


def _dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "extension_id": row["extension_id"],
        "action_id": row["action_id"],
        "parameters": loads(row["parameters"], {}),
        "status": row["status"],
        "summary": row["summary"],
        "progress": loads(row["progress"], {}),
        "receipt_ids": loads(row["receipt_ids"], []),
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "expires_at": row["expires_at"],
        "claimed_at": row["claimed_at"],
        "claim_expires_at": row["claim_expires_at"],
        "completed_at": row["completed_at"],
    }


def touch_poll(conn: sqlite3.Connection, extension_id: str) -> None:
    now_dt = _now_dt()
    now = now_dt.isoformat()
    cutoff = (now_dt - timedelta(seconds=5)).isoformat()
    row = conn.execute(
        "SELECT last_polled_at FROM extensions WHERE id = ?", (extension_id,)
    ).fetchone()
    if row is not None and row["last_polled_at"] and str(row["last_polled_at"]) > cutoff:
        return
    with write_tx(conn):
        conn.execute(
            "UPDATE extensions SET last_polled_at = ?, last_seen_at = ? WHERE id = ?",
            (now, now, extension_id),
        )


def online(conn: sqlite3.Connection, extension_id: str) -> bool:
    row = conn.execute(
        "SELECT last_polled_at FROM extensions WHERE id = ?", (extension_id,)
    ).fetchone()
    if row is None or not row["last_polled_at"]:
        return False
    try:
        last = datetime.fromisoformat(str(row["last_polled_at"]))
    except ValueError:
        return False
    return (_now_dt() - last).total_seconds() <= ONLINE_WINDOW_SECONDS


def expire_stale_invocations(conn: sqlite3.Connection) -> None:
    now = _now()
    stale = conn.execute(
        "SELECT 1 FROM ext_action_invocations WHERE "
        "(status = 'claimed' AND claim_expires_at IS NOT NULL AND claim_expires_at <= ?) "
        "OR (status = 'queued' AND expires_at IS NOT NULL AND expires_at <= ?) LIMIT 1",
        (now, now),
    ).fetchone()
    if stale is None:
        return
    with write_tx(conn):
        conn.execute(
            "UPDATE ext_action_invocations SET status = 'failed', error = ?, updated_at = ?, "
            "completed_at = ? WHERE status = 'claimed' AND claim_expires_at IS NOT NULL "
            "AND claim_expires_at <= ?",
            (
                "The extension stopped before finishing this action. Click the action again to "
                "retry.",
                now,
                now,
                now,
            ),
        )
        conn.execute(
            "UPDATE ext_action_invocations SET status = 'expired', updated_at = ?, completed_at = ? "
            "WHERE status = 'queued' AND expires_at IS NOT NULL AND expires_at <= ?",
            (now, now, now),
        )


def invoke_action(
    conn: sqlite3.Connection,
    extension_id: str,
    action_id: str,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Queue one action click for the extension to pick up by long polling."""
    ext = get_extension(conn, extension_id)
    if ext is None:
        raise ActionError("Extension not found.")
    if ext["revoked_at"] is not None:
        raise ActionError("This extension is revoked. Add it again to run actions.")
    action = next((a for a in ext["actions"] if a.get("id") == action_id), None)
    if action is None:
        raise ActionError(f"Extension '{extension_id}' does not declare an action '{action_id}'.")
    if parameters is None:
        parameters = {}
    if not isinstance(parameters, dict):
        raise ActionError("Action parameters must be an object.")
    is_online = online(conn, extension_id)
    when_offline = str(action.get("when_offline") or "disable")
    expires_at = None
    if not is_online:
        if when_offline != "queue":
            raise ActionError(
                "This extension is offline. Wait until it is polling again, or set its action to "
                "queue while offline in the manifest."
            )
        expires_at = (_now_dt() + timedelta(seconds=QUEUE_TTL_SECONDS)).isoformat()
    now = _now()
    inv_id = "act_" + __import__("secrets").token_hex(8)
    with write_tx(conn):
        conn.execute(
            """
            INSERT INTO ext_action_invocations (
                id, extension_id, action_id, parameters, status, created_at, updated_at, expires_at
            ) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?)
            """,
            (inv_id, extension_id, action_id, json.dumps(parameters, sort_keys=True), now, now, expires_at),
        )
    emit_event(
        conn,
        "action.queued",
        extension_id=extension_id,
        payload={"invocation_id": inv_id, "action_id": action_id},
    )
    row = conn.execute("SELECT * FROM ext_action_invocations WHERE id = ?", (inv_id,)).fetchone()
    return _dict(row)


def claim_next_action(
    conn: sqlite3.Connection, identity: ExtensionIdentity
) -> dict[str, Any] | None:
    """Atomically claim the oldest queued action for this extension, or return None."""
    expire_stale_invocations(conn)
    touch_poll(conn, identity.extension_id)
    now_dt = _now_dt()
    now = now_dt.isoformat()
    ext_row = conn.execute(
        "SELECT actions_json, revoked_at, paused_at FROM extensions WHERE id = ?",
        (identity.extension_id,),
    ).fetchone()
    if ext_row is None or ext_row["revoked_at"] is not None:
        return None
    actions = {a.get("id"): a for a in loads(ext_row["actions_json"], []) if isinstance(a, dict)}
    row = conn.execute(
        """
        SELECT * FROM ext_action_invocations
        WHERE extension_id = ? AND status = 'queued'
          AND (expires_at IS NULL OR expires_at > ?)
        ORDER BY created_at, id LIMIT 1
        """,
        (identity.extension_id, now),
    ).fetchone()
    if row is None:
        return None
    with write_tx(conn):
        claimed_at = now
        claim_exp = (now_dt + timedelta(seconds=CLAIM_TIMEOUT_SECONDS)).isoformat()
        cur = conn.execute(
            "UPDATE ext_action_invocations SET status = 'claimed', claimed_at = ?, "
            "claim_expires_at = ?, updated_at = ? WHERE id = ? AND status = 'queued'",
            (claimed_at, claim_exp, now, row["id"]),
        )
        if cur.rowcount == 0:
            return None
        action_id = str(row["action_id"])
        action_spec = actions.get(action_id)
        if action_spec is None:
            conn.execute(
                "UPDATE ext_action_invocations SET status = 'failed', error = ?, updated_at = ?, "
                "completed_at = ? WHERE id = ?",
                (
                    "This action is no longer declared by the extension manifest.",
                    now,
                    now,
                    row["id"],
                ),
            )
            return None
        declared_scopes = action_spec.get("scopes") or []
        task_scopes = list(
            intersect_scopes(
                declared_scopes if declared_scopes else identity.scopes,
                identity.scopes,
            )
        )
        task_token, _prefix = create_task_token(
            conn,
            extension_id=identity.extension_id,
            invocation_id=str(row["id"]),
            scopes=task_scopes,
            ttl_seconds=CLAIM_TIMEOUT_SECONDS,
        )
    return {
        "invocation_id": row["id"],
        "action_id": row["action_id"],
        "parameters": loads(row["parameters"], {}),
        "task_token": task_token,
        "expires_at": claim_exp,
        "claim_timeout_seconds": CLAIM_TIMEOUT_SECONDS,
    }


def _invocation_for_task(
    conn: sqlite3.Connection, identity: ExtensionIdentity, invocation_id: str
) -> sqlite3.Row:
    if not identity.task_invocation_id or identity.task_invocation_id != invocation_id:
        raise ActionError("This task token does not belong to that action invocation.")
    ext = conn.execute(
        "SELECT revoked_at, paused_at FROM extensions WHERE id = ?", (identity.extension_id,)
    ).fetchone()
    if ext is None or ext["revoked_at"] is not None or ext["paused_at"] is not None:
        raise ActionError("This extension is revoked or paused.")
    row = conn.execute(
        "SELECT * FROM ext_action_invocations WHERE id = ? AND extension_id = ?",
        (invocation_id, identity.extension_id),
    ).fetchone()
    if row is None:
        raise ActionError("Action invocation not found.")
    if row["status"] != "claimed":
        raise ActionError(f"This action is already {row['status']}.")
    if row["claim_expires_at"] is not None and str(row["claim_expires_at"]) <= _now():
        raise ActionError("This action claim has expired.")
    return row


def update_progress(
    conn: sqlite3.Connection,
    identity: ExtensionIdentity,
    invocation_id: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    progress = {}
    for key in ("message", "percent", "stage"):
        if key in body and body[key] is not None:
            progress[key] = body[key]
    if "percent" in progress:
        try:
            pct = float(progress["percent"])
        except (TypeError, ValueError) as exc:
            raise ActionError("percent must be a number.") from exc
        progress["percent"] = max(0.0, min(100.0, pct))
    if "message" in progress:
        progress["message"] = str(progress["message"])[:500]
    now = _now()
    with write_tx(conn):
        _invocation_for_task(conn, identity, invocation_id)
        cur = conn.execute(
            "UPDATE ext_action_invocations SET progress = ?, updated_at = ? "
            "WHERE id = ? AND status = 'claimed'",
            (json.dumps(progress, sort_keys=True), now, invocation_id),
        )
        if cur.rowcount == 0:
            raise ActionError("This action is no longer claimed.")
    row = conn.execute("SELECT * FROM ext_action_invocations WHERE id = ?", (invocation_id,)).fetchone()
    return _dict(row)


def complete_action(
    conn: sqlite3.Connection,
    identity: ExtensionIdentity,
    invocation_id: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    ok = body.get("status", "done")
    if ok not in ("done", "failed"):
        raise ActionError("status must be 'done' or 'failed'.")
    summary = str(body.get("summary") or "")[:1000] or None
    error = str(body.get("error") or "")[:1000] or None
    if ok == "failed" and not error:
        error = summary or "The extension reported that the action failed."
    receipt_ids = body.get("receipt_ids") or []
    if not isinstance(receipt_ids, list) or not all(isinstance(x, str) for x in receipt_ids):
        raise ActionError("receipt_ids must be a list of receipt ids.")
    now = _now()
    with write_tx(conn):
        row = _invocation_for_task(conn, identity, invocation_id)
        cur = conn.execute(
            "UPDATE ext_action_invocations SET status = ?, summary = ?, error = ?, "
            "receipt_ids = ?, updated_at = ?, completed_at = ? "
            "WHERE id = ? AND status = 'claimed'",
            (ok, summary, error, json.dumps(receipt_ids), now, now, invocation_id),
        )
        if cur.rowcount == 0:
            raise ActionError("This action is no longer claimed.")
        conn.execute(
            "UPDATE ext_task_tokens SET revoked_at = ? WHERE invocation_id = ? AND revoked_at IS NULL",
            (now, invocation_id),
        )
        emit_event(
            conn,
            f"action.{ok}",
            extension_id=identity.extension_id,
            payload={"invocation_id": invocation_id, "action_id": row["action_id"]},
        )
    updated = conn.execute(
        "SELECT * FROM ext_action_invocations WHERE id = ?", (invocation_id,)
    ).fetchone()
    return _dict(updated)


def list_invocations(
    conn: sqlite3.Connection, extension_id: str, *, limit: int = 10
) -> list[dict[str, Any]]:
    expire_stale_invocations(conn)
    rows = conn.execute(
        "SELECT * FROM ext_action_invocations WHERE extension_id = ? ORDER BY created_at DESC LIMIT ?",
        (extension_id, int(limit)),
    ).fetchall()
    return [_dict(r) for r in rows]


__all__ = [
    "ActionError",
    "CLAIM_TIMEOUT_SECONDS",
    "ONLINE_WINDOW_SECONDS",
    "QUEUE_TTL_SECONDS",
    "claim_next_action",
    "complete_action",
    "expire_stale_invocations",
    "invoke_action",
    "list_invocations",
    "online",
    "touch_poll",
    "update_progress",
]
