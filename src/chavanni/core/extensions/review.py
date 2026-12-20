"""Receipts, durable To review queue, statement submissions, change review and events (#204/#2)."""

from __future__ import annotations

import functools
import hashlib
import json
import os
import secrets
import sqlite3
import threading
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx
from chavanni.core.extensions import changes as ext_changes
from chavanni.core.extensions import reports as ext_reports
from chavanni.core.extensions.manifest import DEFAULT_LIMITS
from chavanni.core.extensions.manifest import ManifestError as _ManifestError
from chavanni.core.extensions.scopes import require_scope, scope_granted
from chavanni.core.extensions.staging import (
    StagedFile,
    StagingError,
    cleanup_staged_row,
    delete_staged,
    read_staged_bytes,
    record_staged_file,
    sha256_hex,
    staged_file_exists,
    store_staged_bytes,
)
from chavanni.core.extensions.tokens import (
    ExtensionIdentity,
    emit_event,
    get_extension,
    loads,
)
from chavanni.core.ingest.models import (
    ImportPreview,
    IngestionError,
    PasswordRequiredError,
)
from chavanni.core.ingest.pipeline.commit import commit_import
from chavanni.core.ingest.pipeline.common import commit_blockers
from chavanni.core.ingest.pipeline.preview import preview_import_with_auto_unlock, preview_statement
from chavanni.core.ingest.standard_statement import (
    STANDARD_SOURCE_KIND,
    parse_standard_statement_bytes,
)
from chavanni.core.ledger.corporate_actions import CorporateActionConflict, CorporateActionError
from chavanni.core.log_redaction import redact_text

PENDING_RECEIPT_STATUSES = ("received", "staged", "needs_review")
PENDING_REVIEW_STATUSES = ("needs_review", "needs_info", "failed", "recovery")
_TERMINAL_RECEIPT_STATUSES = ("applied", "rejected", "failed", "expired", "withdrawn", "undone")
_SUBMIT_LOCK = threading.RLock()


def _serialized(fn):
    """Serialize submission check+insert inside this single-process web server."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _SUBMIT_LOCK:
            return fn(*args, **kwargs)

    return wrapper


class RetryKeyConflict(ValueError):
    """The same retry key was sent with different content."""


class ReviewError(ValueError):
    """A review action that cannot be completed; the message is safe to show."""


class StalePreviewError(ReviewError):
    """The ledger changed since the preview was made."""


class NotFound(ReviewError):
    """No such receipt or item."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_receipt_id() -> str:
    return "rcpt_" + secrets.token_hex(12)


def _parse_iso(value: object) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def clean_expiry(value: object) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        try:
            return (datetime.fromtimestamp(float(value), UTC)).isoformat()
        except (OverflowError, OSError, ValueError) as exc:
            raise ReviewError("expires_at is not a valid timestamp.") from exc
    parsed = _parse_iso(value)
    if parsed is None:
        raise ReviewError("expires_at must be an ISO timestamp.")
    if parsed <= datetime.now(UTC):
        raise ReviewError("expires_at must be in the future.")
    return parsed.astimezone(UTC).isoformat()


def receipt_dto(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "extension_id": row["extension_id"],
        "kind": row["kind"],
        "retry_key": row["retry_key"],
        "status": row["status"],
        "detail": row["status_detail"],
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "expires_at": row["expires_at"],
        "supersedes": row["supersedes"],
        "superseded_by": row["superseded_by"],
        "review_id": row["review_id"],
        "metadata": loads(row["metadata"], {}),
    }


def _receipt(conn: sqlite3.Connection, receipt_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM ext_receipts WHERE id = ?", (receipt_id,)).fetchone()
    if row is None:
        raise NotFound("Receipt not found.")
    return row


def _review_row(conn: sqlite3.Connection, review_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM review_items WHERE id = ?", (review_id,)).fetchone()
    if row is None:
        raise NotFound("Review item not found.")
    return row


def _change_set_for_item(conn: sqlite3.Connection, item: sqlite3.Row) -> sqlite3.Row | None:
    if item["kind"] != "change_set":
        return None
    if item["receipt_id"]:
        row = conn.execute(
            "SELECT * FROM change_sets WHERE receipt_id = ? ORDER BY id DESC LIMIT 1",
            (item["receipt_id"],),
        ).fetchone()
        if row is not None:
            return row
    return conn.execute(
        "SELECT * FROM change_sets WHERE extension_id = ? ORDER BY id DESC LIMIT 1",
        (item["extension_id"],),
    ).fetchone()


def _change_set_for_receipt(conn: sqlite3.Connection, receipt_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM change_sets WHERE receipt_id = ? ORDER BY id DESC LIMIT 1", (receipt_id,)
    ).fetchone()


def _change_set_review_id(conn: sqlite3.Connection, change_set: sqlite3.Row) -> int | None:
    row = conn.execute(
        "SELECT id FROM review_items WHERE receipt_id = ? ORDER BY id LIMIT 1",
        (change_set["receipt_id"],),
    ).fetchone()
    return int(row["id"]) if row is not None else None


def expire_overdue(conn: sqlite3.Connection) -> int:
    """Expire submissions past their expiry, emitting the matching outcome events."""
    now = _now()
    rows = conn.execute(
        "SELECT * FROM ext_receipts WHERE expires_at IS NOT NULL AND expires_at <= ? "
        "AND status IN ('received', 'staged', 'needs_review')",
        (now,),
    ).fetchall()
    if not rows:
        return 0
    count = 0
    with write_tx(conn):
        for row in rows:
            cur = conn.execute(
                "UPDATE ext_receipts SET status = 'expired', status_detail = ?, updated_at = ? "
                "WHERE id = ? AND status IN ('received', 'staged', 'needs_review')",
                (
                    "The submission expired before it was reviewed.",
                    now,
                    row["id"],
                ),
            )
            if cur.rowcount == 0:
                continue
            count += 1
            cs = _change_set_for_receipt(conn, str(row["id"]))
            close_item = row["review_id"] is not None and _may_close_review_item(
                conn, int(row["review_id"]), exclude_receipt_id=str(row["id"])
            )
            if close_item:
                conn.execute(
                    "UPDATE review_items SET status = 'expired', updated_at = ?, decided_at = ?, "
                    "summary = json_set(COALESCE(NULLIF(summary, ''), '{}'), '$.expired', 1) "
                    "WHERE id = ? AND status IN ('needs_review', 'needs_info', 'failed', 'recovery')",
                    (now, now, int(row["review_id"])),
                )
            if cs is not None and close_item:
                conn.execute(
                    "UPDATE change_sets SET status = 'expired', updated_at = ? WHERE id = ? "
                    "AND status = 'needs_review'",
                    (now, int(cs["id"])),
                )
                emit_event(
                    conn,
                    "change.expired",
                    extension_id=row["extension_id"],
                    payload={"receipt_id": row["id"], "change_set_id": int(cs["id"])},
                )
            else:
                emit_event(
                    conn,
                    "file.expired",
                    extension_id=row["extension_id"],
                    payload={"receipt_id": row["id"]},
                )
    return count


def _limit_error(conn: sqlite3.Connection, identity: ExtensionIdentity) -> str | None:
    ext = get_extension(conn, identity.extension_id)
    if ext is None:
        return "Extension not found."
    limits = {**DEFAULT_LIMITS, **(ext.get("limits") or {})}
    day_ago = (datetime.now(UTC).timestamp()) - 24 * 3600
    count = 0
    for row in conn.execute(
        "SELECT created_at FROM ext_receipts WHERE extension_id = ?", (identity.extension_id,)
    ):
        dt = _parse_iso(row["created_at"])
        if dt is not None and dt.timestamp() >= day_ago:
            count += 1
    if count >= int(limits["submissions_per_day"]):
        return (
            f"This extension reached its limit of {limits['submissions_per_day']} submissions "
            "per day. Try again later or raise the limit in Settings → Connections."
        )
    pending = conn.execute(
        "SELECT count(*) FROM review_items WHERE origin = 'extension' AND extension_id = ? "
        "AND status IN ('needs_review', 'needs_info', 'failed', 'recovery')",
        (identity.extension_id,),
    ).fetchone()[0]
    if int(pending) >= int(limits["max_pending"]):
        return (
            f"This extension has {limits['max_pending']} items waiting in Inbox → To review, "
            "its limit. Review or reject some items first."
        )
    return None


def _create_failed_receipt(
    conn: sqlite3.Connection,
    *,
    extension_id: str,
    kind: str,
    retry_key: str,
    content_sha: str,
    error: str,
    filename: str | None = None,
    staged_path: str | None = None,
    create_review: bool = True,
    status: str = "failed",
    metadata: Mapping[str, object] | None = None,
    supersedes: str | None = None,
    expires_at: str | None = None,
) -> dict[str, Any]:
    rid = _new_receipt_id()
    now = _now()
    review_id = None
    meta = dict(metadata or {})
    refusal = str(meta.get("refusal") or "")
    if refusal in ("limit", "staging"):
        meta.setdefault("temporary", True)
    with write_tx(conn):
        if create_review and refusal in ("limit", "size", "type", "staging"):
            existing_failed = conn.execute(
                "SELECT id FROM review_items WHERE kind = ? AND origin = 'extension' "
                "AND extension_id = ? AND status = 'failed' "
                "AND json_extract(summary, '$.refusal') = ? ORDER BY id LIMIT 1",
                ("change_set" if kind == "change" else "statement", extension_id, refusal),
            ).fetchone()
            if existing_failed is not None:
                review_id = int(existing_failed["id"])
                conn.execute(
                    "UPDATE review_items SET receipt_id = ?, filename = ?, summary = ?, "
                    "staged_path = ?, updated_at = ? WHERE id = ?",
                    (
                        rid,
                        filename,
                        json.dumps({"parse_status": status, "error": error, "refusal": refusal}),
                        staged_path,
                        now,
                        review_id,
                    ),
                )
        if create_review and review_id is None:
            cur = conn.execute(
                """
                INSERT INTO review_items (
                    kind, status, origin, extension_id, receipt_id, filename, sha256,
                    summary, staged_path, created_at, updated_at
                ) VALUES (?, ?, 'extension', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "change_set" if kind == "change" else "statement",
                    status,
                    extension_id,
                    rid,
                    filename,
                    content_sha if kind != "change" else None,
                    json.dumps({"parse_status": status, "error": error, "refusal": refusal}),
                    staged_path,
                    now,
                    now,
                ),
            )
            review_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO ext_receipts (
                id, extension_id, kind, retry_key, content_sha256, status, status_detail,
                error, metadata, created_at, updated_at, expires_at, supersedes, review_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rid,
                extension_id,
                kind,
                retry_key,
                content_sha,
                status,
                "Could not accept this submission."
                if retry_key
                else "Could not accept this submission.",
                error,
                json.dumps(meta),
                now,
                now,
                expires_at,
                supersedes,
                review_id,
            ),
        )
    if review_id is not None:
        emit_event(
            conn,
            "file.failed" if kind != "change" else "change.failed",
            extension_id=extension_id,
            payload={"receipt_id": rid, "review_id": review_id, "reason": redact_text(error)},
        )
    else:
        emit_event(
            conn,
            "file.failed" if kind != "change" else "change.failed",
            extension_id=extension_id,
            payload={"receipt_id": rid, "reason": redact_text(error)},
        )
    return receipt_dto(_receipt(conn, rid))


def _existing_retry(
    conn: sqlite3.Connection, extension_id: str, retry_key: str, content_sha: str
) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM ext_receipts WHERE extension_id = ? AND retry_key = ?",
        (extension_id, retry_key),
    ).fetchone()
    if row is None:
        return None
    if str(row["content_sha256"]) != content_sha:
        raise RetryKeyConflict(
            "This retry key was already used with different content. Use a new retry key for a "
            "different file or proposal."
        )
    meta = loads(row["metadata"], {})
    if row["status"] == "failed" and isinstance(meta, dict) and meta.get("temporary"):
        # A limit or disk-full refusal is retryable with the same key and content.
        with write_tx(conn):
            conn.execute("DELETE FROM ext_receipts WHERE id = ?", (row["id"],))
            if row["review_id"] is not None:
                still = conn.execute(
                    "SELECT count(*) FROM ext_receipts WHERE review_id = ?", (row["review_id"],)
                ).fetchone()[0]
                if int(still) == 0:
                    conn.execute(
                        "DELETE FROM review_items WHERE id = ? AND status = 'failed'",
                        (int(row["review_id"]),),
                    )
        return None
    return receipt_dto(row)


def _withdraw_receipt_in_tx(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    superseded_by: str | None = None,
    detail: str = "Withdrawn by the extension.",
) -> None:
    now = _now()
    if row["status"] == "withdrawn":
        return
    if row["status"] not in PENDING_RECEIPT_STATUSES:
        raise ReviewError(f"This submission is already {row['status']} and cannot be withdrawn.")
    conn.execute(
        "UPDATE ext_receipts SET status = 'withdrawn', status_detail = ?, updated_at = ?, "
        "superseded_by = COALESCE(?, superseded_by) WHERE id = ?",
        (detail, now, superseded_by, row["id"]),
    )
    close_item = row["review_id"] is not None and _may_close_review_item(
        conn, int(row["review_id"]), exclude_receipt_id=str(row["id"])
    )
    if close_item:
        conn.execute(
            "UPDATE review_items SET status = 'withdrawn', updated_at = ?, decided_at = ? "
            "WHERE id = ? AND status IN ('needs_review', 'needs_info', 'failed', 'recovery')",
            (now, now, int(row["review_id"])),
        )
    cs = _change_set_for_receipt(conn, str(row["id"]))
    if cs is not None and close_item:
        conn.execute(
            "UPDATE change_sets SET status = 'withdrawn', updated_at = ? WHERE id = ? "
            "AND status = 'needs_review'",
            (now, int(cs["id"])),
        )
        emit_event(
            conn,
            "change.withdrawn",
            extension_id=row["extension_id"],
            payload={"receipt_id": row["id"], "change_set_id": int(cs["id"])},
        )
    else:
        emit_event(
            conn,
            "file.withdrawn",
            extension_id=row["extension_id"],
            payload={"receipt_id": row["id"]},
        )


def _validate_supersede(
    conn: sqlite3.Connection, extension_id: str, supersedes: str | None
) -> sqlite3.Row | None:
    if not supersedes:
        return None
    old = conn.execute(
        "SELECT * FROM ext_receipts WHERE id = ? AND extension_id = ?", (supersedes, extension_id)
    ).fetchone()
    if old is None:
        raise ReviewError("The receipt named in supersedes was not found for this extension.")
    if old["status"] not in PENDING_RECEIPT_STATUSES:
        raise ReviewError(
            f"The receipt named in supersedes is already {old['status']} and cannot be superseded."
        )
    return old


def _file_dedup(conn: sqlite3.Connection, sha: str) -> tuple[str, str] | None:
    """Existing committed/rejected/undone state for a file hash across all routes."""
    imp = conn.execute(
        "SELECT id, status, filename FROM import_files WHERE sha256 = ? ORDER BY id DESC LIMIT 1",
        (sha,),
    ).fetchone()
    if imp is not None:
        if imp["status"] == "committed":
            return "applied", "No new import: this file is already imported."
        if imp["status"] == "reversed":
            return (
                "undone",
                "This file's earlier import was undone. Automated re-delivery does not reopen it; "
                "upload it manually in Inbox to import it again.",
            )
    rejected = conn.execute(
        "SELECT id, status FROM review_items WHERE sha256 = ? AND origin = 'extension' "
        "AND status IN ('rejected', 'withdrawn', 'expired', 'undone') ORDER BY id DESC LIMIT 1",
        (sha,),
    ).fetchone()
    if rejected is not None:
        return str(rejected["status"]), (
            f"This file was already {rejected['status']}. Automated re-delivery does not reopen it."
        )
    return None


def _pending_item_by_sha(conn: sqlite3.Connection, sha: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM review_items WHERE sha256 = ? AND kind = 'statement' "
        "AND status IN ('needs_review', 'needs_info', 'recovery') ORDER BY id LIMIT 1",
        (sha,),
    ).fetchone()


def _insert_receipt(
    conn: sqlite3.Connection,
    *,
    receipt_id: str,
    extension_id: str,
    kind: str,
    retry_key: str,
    content_sha: str,
    status: str,
    detail: str,
    review_id: int | None,
    expires_at: str | None,
    supersedes: str | None,
    metadata: Mapping[str, object] | None = None,
) -> None:
    now = _now()
    conn.execute(
        """
        INSERT INTO ext_receipts (
            id, extension_id, kind, retry_key, content_sha256, status, status_detail,
            metadata, created_at, updated_at, expires_at, supersedes, review_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            receipt_id,
            extension_id,
            kind,
            retry_key,
            content_sha,
            status,
            detail,
            json.dumps(dict(metadata or {})),
            now,
            now,
            expires_at,
            supersedes,
            review_id,
        ),
    )


def _revive_existing_recovery(
    conn: sqlite3.Connection,
    config: Config,
    *,
    extension_id: str,
    retry_key: str,
    raw: bytes,
    filename: str,
    content_type: str = "",
) -> tuple[dict[str, Any], int] | None:
    """Re-stage bytes for an existing same-key receipt whose staged file went missing."""
    row = conn.execute(
        "SELECT * FROM ext_receipts WHERE extension_id = ? AND retry_key = ?",
        (extension_id, retry_key),
    ).fetchone()
    if row is None or row["review_id"] is None:
        return None
    item = conn.execute(
        "SELECT * FROM review_items WHERE id = ?", (int(row["review_id"]),)
    ).fetchone()
    if item is None or item["kind"] != "statement":
        return None
    sha = sha256_hex(raw)
    if str(item["sha256"] or "") != sha:
        return None
    missing = not staged_file_exists(config, sha)
    if item["status"] != "recovery" and not (
        item["status"] in ("needs_review", "needs_info") and missing
    ):
        return None
    try:
        staged = store_staged_bytes(config, raw, filename, content_type=content_type)
    except StagingError:
        return None
    record_staged_file(conn, staged)
    now = _now()
    with write_tx(conn):
        conn.execute(
            "UPDATE review_items SET status = 'needs_review', summary = ?, staged_path = ?, "
            "filename = ?, updated_at = ? WHERE id = ?",
            (
                json.dumps({"parse_status": "pending"}),
                staged.rel_path,
                filename,
                now,
                int(item["id"]),
            ),
        )
        conn.execute(
            "UPDATE ext_receipts SET status = 'staged', status_detail = ?, error = NULL, "
            "updated_at = ? WHERE id = ?",
            ("Received and staged; parsing now.", now, row["id"]),
        )
    emit_event(
        conn,
        "file.staged",
        extension_id=extension_id,
        payload={"receipt_id": row["id"], "review_id": int(item["id"])},
    )
    return receipt_dto(_receipt(conn, row["id"])), int(item["id"])


@_serialized
def submit_file(
    conn: sqlite3.Connection,
    config: Config,
    identity: ExtensionIdentity,
    raw: bytes,
    filename: str,
    *,
    retry_key: str,
    content_type: str = "",
    expires_at: object = None,
    supersedes: str | None = None,
    background_parse: bool = True,
) -> tuple[dict[str, Any], int | None, bool]:
    """Stage a submitted file durably and create its receipt and review item.

    Returns (receipt, review_item_id_to_parse, created). Parsing/auto-apply is done separately
    after the receipt is returned (the route schedules it in the background).
    """
    key = str(retry_key or "").strip()
    if not key or len(key) > 200:
        raise ReviewError("A retry_key is required (1-200 characters).")
    sha = sha256_hex(raw)
    existing = _existing_retry(conn, identity.extension_id, key, sha)
    if existing is not None:
        revived = _revive_existing_recovery(
            conn,
            config,
            extension_id=identity.extension_id,
            retry_key=key,
            raw=raw,
            filename=filename,
            content_type=content_type,
        )
        if revived is not None:
            return revived[0], revived[1], False
        return existing, None, False
    expiry = clean_expiry(expires_at)
    ext = get_extension(conn, identity.extension_id) or {}
    limits = {**DEFAULT_LIMITS, **(ext.get("limits") or {})}
    clean_name = " ".join(str(filename or "upload.dat").split())[:255] or "upload.dat"
    ext_lower = os.path.splitext(clean_name)[1].lower()
    allowed_exts = [str(x).lower() for x in limits.get("allowed_extensions") or []]
    limit_reason = _limit_error(conn, identity)
    if limit_reason:
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="file",
                retry_key=key,
                content_sha=sha,
                error=limit_reason,
                filename=clean_name,
                expires_at=expiry,
                metadata={"refusal": "limit"},
                supersedes=supersedes,
                status="failed",
            ),
            None,
            True,
        )
    if len(raw) > int(limits["max_file_bytes"]):
        reason = (
            f"The file is {len(raw)} bytes, above this extension's {limits['max_file_bytes']} "
            "byte file limit."
        )
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="file",
                retry_key=key,
                content_sha=sha,
                error=reason,
                filename=clean_name,
                expires_at=expiry,
                metadata={"refusal": "size" if "file limit" in reason else "type"},
                supersedes=supersedes,
                status="failed",
            ),
            None,
            True,
        )
    if allowed_exts and ext_lower not in allowed_exts:
        reason = (
            f"File type '{ext_lower or '(none)'}' is not allowed for this extension. Allowed: "
            + ", ".join(allowed_exts)
        )
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="file",
                retry_key=key,
                content_sha=sha,
                error=reason,
                filename=clean_name,
                expires_at=expiry,
                metadata={"refusal": "size" if "file limit" in reason else "type"},
                supersedes=supersedes,
                status="failed",
            ),
            None,
            True,
        )
    old_to_supersede = _validate_supersede(conn, identity.extension_id, supersedes)
    # Automated re-delivery of a rejected/undone/duplicate file never reopens it.
    dedup = _file_dedup(conn, sha)
    if dedup is not None and dedup[0] != "applied":
        status_value, detail = dedup
        rid = _new_receipt_id()
        if old_to_supersede is not None:
            with write_tx(conn):
                _withdraw_receipt_in_tx(
                    conn,
                    old_to_supersede,
                    superseded_by=rid,
                    detail="Superseded by a new submission.",
                )
        with write_tx(conn):
            _insert_receipt(
                conn,
                receipt_id=rid,
                extension_id=identity.extension_id,
                kind="file",
                retry_key=key,
                content_sha=sha,
                status=status_value,
                detail=detail,
                review_id=None,
                expires_at=expiry,
                supersedes=supersedes,
                metadata={"outcome": status_value, "duplicate": True},
            )
        return receipt_dto(_receipt(conn, rid)), None, True
    try:
        staged = store_staged_bytes(config, raw, clean_name, content_type=content_type)
    except StagingError as exc:
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="file",
                retry_key=key,
                content_sha=sha,
                error=str(exc),
                filename=clean_name,
                expires_at=expiry,
                metadata={"refusal": "staging"},
                supersedes=supersedes,
                status="failed",
            ),
            None,
            True,
        )
    record_staged_file(conn, staged)
    if dedup is not None and dedup[0] == "applied":
        rid = _new_receipt_id()
        with write_tx(conn):
            if old_to_supersede is not None:
                _withdraw_receipt_in_tx(
                    conn,
                    old_to_supersede,
                    superseded_by=rid,
                    detail="Superseded by a new submission.",
                )
            _insert_receipt(
                conn,
                receipt_id=rid,
                extension_id=identity.extension_id,
                kind="file",
                retry_key=key,
                content_sha=sha,
                status="applied",
                detail=dedup[1],
                review_id=None,
                expires_at=expiry,
                supersedes=supersedes,
                metadata={"outcome": "duplicate"},
            )
        return receipt_dto(_receipt(conn, rid)), None, True
    pending = _pending_item_by_sha(conn, sha)
    rid = _new_receipt_id()
    if pending is not None:
        revived = pending["status"] == "recovery"
        with write_tx(conn):
            _insert_receipt(
                conn,
                receipt_id=rid,
                extension_id=identity.extension_id,
                kind="file",
                retry_key=key,
                content_sha=sha,
                status="needs_review",
                detail="Waiting in Inbox → To review.",
                review_id=int(pending["id"]),
                expires_at=expiry,
                supersedes=supersedes,
                metadata={"deduplicated": True},
            )
            if old_to_supersede is not None:
                _withdraw_receipt_in_tx(
                    conn,
                    old_to_supersede,
                    superseded_by=rid,
                    detail="Superseded by a new submission.",
                )
            if revived:
                conn.execute(
                    "UPDATE review_items SET status = 'needs_review', summary = ?, "
                    "staged_path = ?, updated_at = ? WHERE id = ?",
                    (
                        json.dumps({"parse_status": "pending"}),
                        staged.rel_path,
                        _now(),
                        int(pending["id"]),
                    ),
                )
        return (
            receipt_dto(_receipt(conn, rid)),
            int(pending["id"]) if revived else None,
            True,
        )
    now = _now()
    with write_tx(conn):
        if old_to_supersede is not None:
            _withdraw_receipt_in_tx(
                conn,
                old_to_supersede,
                superseded_by=rid,
                detail="Superseded by a new submission.",
            )
        cur = conn.execute(
            """
            INSERT INTO review_items (
                kind, status, origin, extension_id, receipt_id, filename, sha256,
                summary, staged_path, created_at, updated_at
            ) VALUES ('statement', 'needs_review', 'extension', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                identity.extension_id,
                rid,
                clean_name,
                sha,
                json.dumps({"parse_status": "pending"}),
                staged.rel_path,
                now,
                now,
            ),
        )
        review_id = int(cur.lastrowid)
        _insert_receipt(
            conn,
            receipt_id=rid,
            extension_id=identity.extension_id,
            kind="file",
            retry_key=key,
            content_sha=sha,
            status="staged",
            detail="Received and staged; parsing now.",
            review_id=review_id,
            expires_at=expiry,
            supersedes=supersedes,
            metadata={"filename": clean_name},
        )
    emit_event(
        conn,
        "file.staged",
        extension_id=identity.extension_id,
        payload={"receipt_id": rid, "review_id": review_id},
    )
    return receipt_dto(_receipt(conn, rid)), review_id, True


@_serialized
def submit_statement(
    conn: sqlite3.Connection,
    config: Config,
    identity: ExtensionIdentity,
    statement: object,
    *,
    retry_key: str,
    expires_at: object = None,
    supersedes: str | None = None,
) -> tuple[dict[str, Any], int | None, bool]:
    """Accept a standard statement JSON submission (the same flow as a parsed file)."""
    canonical = json.dumps(statement, sort_keys=True, separators=(",", ":")).encode("utf-8")
    sha = sha256_hex(canonical)
    key = str(retry_key or "").strip()
    if not key or len(key) > 200:
        raise ReviewError("A retry_key is required (1-200 characters).")
    existing = _existing_retry(conn, identity.extension_id, key, sha)
    if existing is not None:
        revived = _revive_existing_recovery(
            conn,
            config,
            extension_id=identity.extension_id,
            retry_key=key,
            raw=canonical,
            filename="statement.json",
            content_type="application/json",
        )
        if revived is not None:
            return revived[0], revived[1], False
        return existing, None, False
    expiry = clean_expiry(expires_at)
    limit_reason = _limit_error(conn, identity)
    if limit_reason:
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="statement",
                retry_key=key,
                content_sha=sha,
                error=limit_reason,
                filename="statement.json",
                expires_at=expiry,
                metadata={"refusal": "limit"},
                supersedes=supersedes,
            ),
            None,
            True,
        )
    ext = get_extension(conn, identity.extension_id) or {}
    limits = {**DEFAULT_LIMITS, **(ext.get("limits") or {})}
    if len(canonical) > int(limits["max_file_bytes"]):
        reason = (
            f"The statement is {len(canonical)} bytes, above this extension's "
            f"{limits['max_file_bytes']} byte file limit."
        )
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="statement",
                retry_key=key,
                content_sha=sha,
                error=reason,
                filename="statement.json",
                expires_at=expiry,
                metadata={"refusal": "size"},
                supersedes=supersedes,
            ),
            None,
            True,
        )
    old_to_supersede = _validate_supersede(conn, identity.extension_id, supersedes)
    try:
        filename = "statement.json"
        staged = store_staged_bytes(config, canonical, filename, content_type="application/json")
    except StagingError as exc:
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="statement",
                retry_key=key,
                content_sha=sha,
                error=str(exc),
                filename="statement.json",
                expires_at=expiry,
                metadata={"refusal": "staging"},
                supersedes=supersedes,
            ),
            None,
            True,
        )
    record_staged_file(conn, staged)
    dedup = _file_dedup(conn, sha)
    if dedup is not None:
        status_value, detail = dedup
        rid = _new_receipt_id()
        with write_tx(conn):
            if old_to_supersede is not None:
                _withdraw_receipt_in_tx(
                    conn,
                    old_to_supersede,
                    superseded_by=rid,
                    detail="Superseded by a new submission.",
                )
            _insert_receipt(
                conn,
                receipt_id=rid,
                extension_id=identity.extension_id,
                kind="statement",
                retry_key=key,
                content_sha=sha,
                status=status_value,
                detail=detail,
                review_id=None,
                expires_at=expiry,
                supersedes=supersedes,
                metadata={"duplicate": True, "outcome": "duplicate"},
            )
        return receipt_dto(_receipt(conn, rid)), None, True
    pending = _pending_item_by_sha(conn, sha)
    if pending is not None:
        rid = _new_receipt_id()
        with write_tx(conn):
            _insert_receipt(
                conn,
                receipt_id=rid,
                extension_id=identity.extension_id,
                kind="statement",
                retry_key=key,
                content_sha=sha,
                status="needs_review",
                detail="Waiting in Inbox → To review.",
                review_id=int(pending["id"]),
                expires_at=expiry,
                supersedes=supersedes,
                metadata={"deduplicated": True},
            )
            if old_to_supersede is not None:
                _withdraw_receipt_in_tx(
                    conn,
                    old_to_supersede,
                    superseded_by=rid,
                    detail="Superseded by a new submission.",
                )
            if pending["status"] == "recovery":
                conn.execute(
                    "UPDATE review_items SET status = 'needs_review', summary = ?, "
                    "staged_path = ?, updated_at = ? WHERE id = ?",
                    (
                        json.dumps({"parse_status": "pending"}),
                        staged.rel_path,
                        _now(),
                        int(pending["id"]),
                    ),
                )
        return (
            receipt_dto(_receipt(conn, rid)),
            int(pending["id"]) if pending["status"] == "recovery" else None,
            True,
        )
    now = _now()
    rid = _new_receipt_id()
    with write_tx(conn):
        if old_to_supersede is not None:
            _withdraw_receipt_in_tx(
                conn,
                old_to_supersede,
                superseded_by=rid,
                detail="Superseded by a new submission.",
            )
        cur = conn.execute(
            """
            INSERT INTO review_items (
                kind, status, origin, extension_id, receipt_id, filename, sha256,
                source_kind, summary, staged_path, created_at, updated_at
            ) VALUES ('statement', 'needs_review', 'extension', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                identity.extension_id,
                rid,
                "statement.json",
                sha,
                STANDARD_SOURCE_KIND,
                json.dumps({"parse_status": "pending"}),
                staged.rel_path,
                now,
                now,
            ),
        )
        review_id = int(cur.lastrowid)
        _insert_receipt(
            conn,
            receipt_id=rid,
            extension_id=identity.extension_id,
            kind="statement",
            retry_key=key,
            content_sha=sha,
            status="staged",
            detail="Received and staged; checking now.",
            review_id=review_id,
            expires_at=expiry,
            supersedes=supersedes,
            metadata={"filename": "statement.json"},
        )
    emit_event(
        conn,
        "file.staged",
        extension_id=identity.extension_id,
        payload={"receipt_id": rid, "review_id": review_id},
    )
    return receipt_dto(_receipt(conn, rid)), review_id, True


def _update_receipts_for_review(
    conn: sqlite3.Connection, review_id: int, status: str, detail: str, error: str | None = None
) -> None:
    now = _now()
    conn.execute(
        "UPDATE ext_receipts SET status = ?, status_detail = ?, error = ?, updated_at = ? "
        "WHERE review_id = ? AND status IN ('received', 'staged', 'needs_review')",
        (status, detail, error, now, review_id),
    )


def _other_pending_receipts(
    conn: sqlite3.Connection, review_id: int, *, exclude_receipt_id: str | None = None
) -> int:
    row = conn.execute(
        "SELECT count(*) FROM ext_receipts WHERE review_id = ? "
        "AND status IN ('received', 'staged', 'needs_review') "
        "AND id != COALESCE(?, '')",
        (review_id, exclude_receipt_id),
    ).fetchone()
    return int(row[0])


def _may_close_review_item(
    conn: sqlite3.Connection, review_id: int, *, exclude_receipt_id: str | None = None
) -> bool:
    """A review item shared by producers closes only when its own decision or no receipt remains."""
    item = conn.execute("SELECT origin FROM review_items WHERE id = ?", (review_id,)).fetchone()
    if item is None:
        return False
    if item["origin"] == "manual":
        return False
    return _other_pending_receipts(conn, review_id, exclude_receipt_id=exclude_receipt_id) == 0


def _staged_sha_in_use(conn: sqlite3.Connection, sha: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM review_items WHERE sha256 = ? "
        "AND status IN ('needs_review', 'needs_info', 'failed', 'recovery') LIMIT 1",
        (sha,),
    ).fetchone()
    return row is not None


def _delete_staged(conn: sqlite3.Connection, config: Config, sha: str | None) -> None:
    if not sha or _staged_sha_in_use(conn, sha):
        return
    delete_staged(config, sha)
    cleanup_staged_row(conn, sha)


@_serialized
def cleanup_terminal_staged(conn: sqlite3.Connection, config: Config) -> None:
    """Remove staged bytes that no waiting review item needs any more."""
    rows = conn.execute(
        "SELECT s.sha256 FROM ext_staged_files s WHERE NOT EXISTS ("
        "SELECT 1 FROM review_items r WHERE r.sha256 = s.sha256 "
        "AND r.status IN ('needs_review', 'needs_info', 'failed', 'recovery'))"
    ).fetchall()
    for row in rows:
        _delete_staged(conn, config, str(row["sha256"]))


def _preview_review_keys(conn: sqlite3.Connection, prev: ImportPreview) -> dict[str, list[int]]:
    """Existing instrument/account ids a statement touches, for links from holdings/reconcile/quality."""
    iids: set[int] = set()
    for inst in prev.instruments.values():
        row = None
        if inst.isin:
            row = conn.execute(
                "SELECT id FROM instruments WHERE UPPER(isin) = ? LIMIT 1", (inst.isin.upper(),)
            ).fetchone()
        if row is None and inst.ticker:
            row = conn.execute(
                "SELECT id FROM instruments WHERE UPPER(ticker) = ? LIMIT 1",
                (inst.ticker.upper(),),
            ).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT id FROM instruments WHERE lower(name) = lower(?) LIMIT 1", (inst.name,)
            ).fetchone()
        if row is not None:
            iids.add(int(row["id"]))
    aids: set[int] = set()
    for acc in prev.accounts:
        row = conn.execute(
            "SELECT id FROM accounts WHERE kind = ? AND institution = ? AND external_id = ? "
            "AND status = 'active' ORDER BY id LIMIT 1",
            (acc.kind, acc.institution, acc.external_id),
        ).fetchone()
        if row is not None:
            aids.add(int(row["id"]))
    return {"instrument_ids": sorted(iids), "account_ids": sorted(aids)}


def _statement_preview_summary(
    prev: ImportPreview, conn: sqlite3.Connection | None = None
) -> dict[str, Any]:
    blockers: list[str] = []
    try:
        blockers = commit_blockers(prev)
    except Exception:  # noqa: BLE001 - preview summary must never fail
        blockers = []
    clean = (
        not blockers
        and prev.conflict_count == 0
        and prev.question_count == 0
        and prev.duplicate_count == 0
        and not prev.already_imported
        and prev.export_archive is None
        and not any(
            getattr(u, "needs_confirmation", False)
            or getattr(u, "owner_conflict", None)
            or getattr(u, "owner_choice_required", False)
            or getattr(u, "linked_account_without_pan", False)
            for u in prev.unconfirmed_accounts
        )
        and (prev.new_count > 0 or len(prev.snapshots) > 0)
    )
    out = {
        "parse_status": "ready" if clean else "needs_review",
        "clean": clean,
        "new_count": prev.new_count,
        "duplicate_count": prev.duplicate_count,
        "conflict_count": prev.conflict_count,
        "question_count": prev.question_count,
        "unconfirmed_count": len(prev.unconfirmed_accounts),
        "snapshot_count": len(prev.snapshots),
        "account_count": len(prev.accounts),
        "instrument_count": len(prev.instruments),
        "event_count": len(prev.diff_events),
        "warning_count": len(prev.warnings),
        "source_kind": prev.source_kind,
        "blockers": blockers[:5],
    }
    if conn is not None:
        out.update(_preview_review_keys(conn, prev))
    return out


def _item_waiting(conn: sqlite3.Connection, review_id: int) -> bool:
    row = conn.execute("SELECT status FROM review_items WHERE id = ?", (review_id,)).fetchone()
    return row is not None and str(row["status"]) in (
        "needs_review",
        "needs_info",
        "failed",
        "recovery",
    )


def fail_review_parse(conn: sqlite3.Connection, review_id: int, message: str) -> None:
    """Record an unexpected background parse failure visibly instead of leaving it pending."""
    try:
        item = _review_row(conn, review_id)
    except NotFound:
        return
    if item["status"] in ("applied", "rejected", "withdrawn", "expired", "undone"):
        return
    error = redact_text(message)[:500]
    summary = loads(item["summary"], {})
    if not isinstance(summary, dict):
        summary = {}
    summary.update({"parse_status": "failed", "error": error})
    with write_tx(conn):
        if not _item_waiting(conn, review_id):
            return
        conn.execute(
            "UPDATE review_items SET status = 'failed', summary = ?, updated_at = ? WHERE id = ?",
            (json.dumps(summary), _now(), review_id),
        )
        _update_receipts_for_review(
            conn, review_id, "failed", "Could not read this statement.", error
        )


def _extension_auto_apply_allowed(
    conn: sqlite3.Connection, extension_id: str, now: str | None = None
) -> bool:
    """Auto-apply only for an unpaused, auto-clean extension with a live submitting token."""
    ext = get_extension(conn, extension_id)
    if ext is None:
        return False
    if ext.get("revoked_at") is not None or ext.get("paused_at") is not None:
        return False
    if ext.get("trust_level") != "auto_clean":
        return False
    scopes = tuple(str(x) for x in (ext.get("scopes") or []))
    if not (scope_granted(scopes, "submit:files") or scope_granted(scopes, "submit:statements")):
        return False
    stamp = now or _now()
    token = conn.execute(
        "SELECT 1 FROM extension_tokens WHERE extension_id = ? AND revoked_at IS NULL "
        "AND paused_at IS NULL AND (expires_at IS NULL OR expires_at > ?) LIMIT 1",
        (extension_id, stamp),
    ).fetchone()
    if token is None:
        return False
    legacy = conn.execute(
        "SELECT legacy_mcp_token_id FROM extension_tokens WHERE extension_id = ? "
        "AND revoked_at IS NULL AND paused_at IS NULL AND legacy_mcp_token_id IS NOT NULL LIMIT 1",
        (extension_id,),
    ).fetchone()
    if legacy is not None:
        mcp = conn.execute(
            "SELECT revoked_at, paused_at, expires_at FROM mcp_tokens WHERE id = ?",
            (int(legacy["legacy_mcp_token_id"]),),
        ).fetchone()
        if mcp is not None and (
            mcp["revoked_at"] is not None
            or mcp["paused_at"] is not None
            or (mcp["expires_at"] is not None and str(mcp["expires_at"]) <= stamp)
        ):
            return False
    return True


def process_review_item(conn: sqlite3.Connection, config: Config, review_id: int) -> dict[str, Any]:
    """Parse a staged statement in the background, store the summary and auto-apply if clean."""
    expire_overdue(conn)
    item = _review_row(conn, review_id)
    if item["kind"] != "statement":
        return review_item_dto(conn, config, item)
    if item["status"] in ("applied", "rejected", "withdrawn", "expired", "undone"):
        return review_item_dto(conn, config, item)
    summary = loads(item["summary"], {})
    if not isinstance(summary, dict):
        summary = {}
    if item["origin"] == "manual" and item["status"] != "failed":
        # Manual previews parse on open; only extension items are parsed in the background.
        return review_item_dto(conn, config, item)
    sha = str(item["sha256"] or "")
    try:
        raw = read_staged_bytes(config, sha, item["staged_path"])
    except StagingError as exc:
        now = _now()
        summary.update({"parse_status": "recovery", "error": str(exc)})
        with write_tx(conn):
            if _item_waiting(conn, review_id):
                conn.execute(
                    "UPDATE review_items SET status = 'recovery', summary = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(summary), now, review_id),
                )
                _update_receipts_for_review(
                    conn, review_id, "needs_review", "Staged file missing; needs recovery."
                )
        return review_item_dto(conn, config, _review_row(conn, review_id))
    filename = str(item["filename"] or "upload.dat")
    try:
        if item["source_kind"] == STANDARD_SOURCE_KIND:
            parsed = parse_standard_statement_bytes(raw)
            prev = preview_statement(conn, parsed, sha, filename, force_reparse=False)
        else:
            prev = preview_import_with_auto_unlock(conn, config, raw, filename, force_reparse=False)
    except PasswordRequiredError as exc:
        now = _now()
        summary = {
            "parse_status": "needs_password",
            "error": str(exc),
            "source_kind": None,
        }
        with write_tx(conn):
            if _item_waiting(conn, review_id):
                conn.execute(
                    "UPDATE review_items SET status = 'needs_review', summary = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(summary), now, review_id),
                )
                _update_receipts_for_review(
                    conn, review_id, "needs_review", "Needs the statement password to read."
                )
        return review_item_dto(conn, config, _review_row(conn, review_id))
    except (IngestionError, ValueError) as exc:
        message = redact_text(str(exc))
        now = _now()
        summary = {"parse_status": "failed", "error": message}
        with write_tx(conn):
            if not _item_waiting(conn, review_id):
                return review_item_dto(conn, config, _review_row(conn, review_id))
            conn.execute(
                "UPDATE review_items SET status = 'failed', summary = ?, updated_at = ? WHERE id = ?",
                (json.dumps(summary), now, review_id),
            )
            _update_receipts_for_review(
                conn, review_id, "failed", "Could not read this statement.", message
            )
            emit_event(
                conn,
                "file.failed",
                extension_id=item["extension_id"],
                payload={"receipt_id": item["receipt_id"], "review_id": review_id},
            )
        return review_item_dto(conn, config, _review_row(conn, review_id))

    summary = _statement_preview_summary(prev, conn)
    summary["source_kind"] = prev.source_kind
    now = _now()
    with write_tx(conn):
        if not _item_waiting(conn, review_id):
            return review_item_dto(conn, config, _review_row(conn, review_id))
        conn.execute(
            "UPDATE review_items SET summary = ?, source_kind = ?, status = ?, updated_at = ? "
            "WHERE id = ?",
            (
                json.dumps(summary),
                prev.source_kind,
                "needs_review",
                now,
                review_id,
            ),
        )
        _update_receipts_for_review(
            conn,
            review_id,
            "needs_review",
            _statement_detail_text(summary),
        )
    # Auto-apply clean files only for opt-in extensions and only files read by core parsers.
    ext_id = str(item["extension_id"] or "")
    applied_result = None
    if (
        ext_id
        and summary.get("clean")
        and prev.export_archive is None
        and prev.source_kind != STANDARD_SOURCE_KIND
        and not prev.already_imported
        and _extension_auto_apply_allowed(conn, ext_id)
    ):
        with write_tx(conn):
            if _item_waiting(conn, review_id) and _extension_auto_apply_allowed(conn, ext_id):
                try:
                    applied_result = commit_import(conn, config, prev, raw, review_id=review_id)
                except Exception as exc:  # noqa: BLE001 - record the failure visibly for the owner
                    message = redact_text(str(exc))
                    summary.update(
                        {"parse_status": "failed", "auto_apply_failed": True, "error": message}
                    )
                    conn.execute(
                        "UPDATE review_items SET status = 'failed', summary = ?, updated_at = ? "
                        "WHERE id = ? AND status IN ('needs_review', 'needs_info', 'failed')",
                        (json.dumps(summary), _now(), review_id),
                    )
                    _update_receipts_for_review(
                        conn, review_id, "failed", "Could not commit automatically.", message
                    )
                    emit_event(
                        conn,
                        "file.failed",
                        extension_id=item["extension_id"],
                        payload={"receipt_id": item["receipt_id"], "review_id": review_id},
                    )
    if applied_result is not None:
        cleanup_terminal_staged(conn, config)
    return review_item_dto(conn, config, _review_row(conn, review_id))


def _statement_detail_text(summary: Mapping[str, Any]) -> str:
    if summary.get("parse_status") == "needs_password":
        return "Needs the statement password to read."
    new = int(summary.get("new_count") or 0)
    conflicts = int(summary.get("conflict_count") or 0)
    questions = int(summary.get("question_count") or 0)
    parts = [f"{new} new row(s)"]
    if conflicts:
        parts.append(f"{conflicts} conflict(s)")
    if questions:
        parts.append(f"{questions} question(s)")
    return "Waiting in Inbox → To review (" + ", ".join(parts) + ")."


_COMMITTABLE_REVIEW_STATUSES = ("needs_review", "needs_info", "failed")


def _assert_statement_review_committable(
    conn: sqlite3.Connection, review_id: int, file_sha256: str
) -> sqlite3.Row:
    """Validate a review item inside the commit transaction (race-safe, including expiry)."""
    expire_overdue(conn)
    row = conn.execute("SELECT * FROM review_items WHERE id = ?", (review_id,)).fetchone()
    if row is None or row["kind"] != "statement":
        raise IngestionError("This review item no longer exists.")
    status = str(row["status"])
    if status not in _COMMITTABLE_REVIEW_STATUSES:
        raise IngestionError(
            f"This review item is already {status}. Refresh the Inbox or upload the file again."
        )
    if row["sha256"] and str(row["sha256"]) != file_sha256:
        raise IngestionError("The staged file no longer matches this review item. Upload it again.")
    return row


def _mark_statement_applied_in_tx(conn: sqlite3.Connection, review_id: int, result: Any) -> None:
    now = _now()
    item = _review_row(conn, review_id)
    summary = loads(item["summary"], {})
    if not isinstance(summary, dict):
        summary = {}
    summary.update(
        {
            "import_file_id": result.import_file_id,
            "inserted_events": result.inserted_events,
            "skipped_duplicates": result.skipped_duplicates,
            "inserted_snapshots": result.inserted_snapshots,
            "already_imported": result.already_imported,
        }
    )
    cur = conn.execute(
        "UPDATE review_items SET status = 'applied', summary = ?, updated_at = ?, "
        "decided_at = ? WHERE id = ? AND kind = 'statement' "
        "AND status IN ('needs_review', 'needs_info', 'failed')",
        (json.dumps(summary), now, now, review_id),
    )
    if cur.rowcount != 1:
        raise IngestionError("This review item was already decided. Refresh the Inbox.")
    _update_receipts_for_review(
        conn,
        review_id,
        "applied",
        f"Import committed (#{result.import_file_id}, {result.inserted_events} new event(s)).",
    )
    emit_event(
        conn,
        "import.committed",
        extension_id=item["extension_id"],
        payload={
            "receipt_id": item["receipt_id"],
            "review_id": review_id,
            "import_file_id": result.import_file_id,
        },
    )


def mark_manual_commit(
    conn: sqlite3.Connection, config: Config, review_id: int, result: Any
) -> None:
    """Called by the manual commit route once an import tied to a review item succeeds."""
    with write_tx(conn):
        _mark_statement_applied_in_tx(conn, review_id, result)
    cleanup_terminal_staged(conn, config)


@_serialized
def link_manual_preview(
    conn: sqlite3.Connection,
    config: Config,
    staged: StagedFile,
    *,
    source_kind: str | None,
    preview: ImportPreview | None,
) -> tuple[int, dict[str, Any]]:
    """Create/refresh the durable To review item for a manual upload preview."""
    now = _now()
    existing = conn.execute(
        "SELECT * FROM review_items WHERE sha256 = ? AND kind = 'statement' AND origin = 'manual' "
        "AND status IN ('needs_review', 'needs_info', 'failed', 'recovery') ORDER BY id DESC LIMIT 1",
        (staged.sha256,),
    ).fetchone()
    summary = (
        _statement_preview_summary(preview, conn)
        if preview is not None
        else {"parse_status": "pending"}
    )
    if source_kind:
        summary["source_kind"] = source_kind
    if existing is not None:
        item_id = int(existing["id"])
        with write_tx(conn):
            conn.execute(
                "UPDATE review_items SET summary = ?, source_kind = COALESCE(?, source_kind), "
                "staged_path = ?, filename = ?, status = 'needs_review', updated_at = ? WHERE id = ?",
                (
                    json.dumps(summary),
                    summary.get("source_kind"),
                    staged.rel_path,
                    staged.filename,
                    now,
                    item_id,
                ),
            )
        record_staged_file(conn, staged)
        return item_id, summary
    record_staged_file(conn, staged)
    with write_tx(conn):
        cur = conn.execute(
            """
            INSERT INTO review_items (
                kind, status, origin, extension_id, receipt_id, filename, sha256,
                source_kind, summary, staged_path, created_at, updated_at
            ) VALUES ('statement', 'needs_review', 'manual', NULL, NULL, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                staged.filename,
                staged.sha256,
                summary.get("source_kind"),
                json.dumps(summary),
                staged.rel_path,
                now,
                now,
            ),
        )
        item_id = int(cur.lastrowid)
    return item_id, summary


# ---------------------------------------------------------------------------------------------
# Change sets
# ---------------------------------------------------------------------------------------------


@_serialized
def submit_change(
    conn: sqlite3.Connection,
    config: Config,
    identity: ExtensionIdentity,
    body: dict[str, Any],
    *,
    retry_key: str,
    expires_at: object = None,
    supersedes: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Accept a typed change set, verify evidence, simulate its preview and queue it for review."""
    key = str(retry_key or "").strip()
    if not key or len(key) > 200:
        raise ReviewError("A retry_key is required (1-200 characters).")
    canonical_ops = body.get("operations")
    content_sha = hashlib.sha256(
        json.dumps(
            {
                "operations": canonical_ops,
                "evidence": body.get("evidence"),
                "owner_choice": body.get("owner_choice"),
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode()
    ).hexdigest()
    existing = _existing_retry(conn, identity.extension_id, key, content_sha)
    if existing is not None:
        return existing, False
    expiry = clean_expiry(expires_at)
    try:
        choice_spec = ext_changes.normalize_owner_choice(body.get("owner_choice"))
        # Only the owner chooses via the review form; a producer cannot pre-answer it.
        owner_value = None
        ops = ext_changes.normalize_operations(conn, canonical_ops)
        if choice_spec is None and any(op.get("action_kind") == "$CHOICE" for op in ops):
            raise ext_changes.ChangeError(
                "A corporate action without action_kind must declare an owner_choice at the top "
                "of the change set."
            )
        for required_scope in sorted(ext_changes.required_propose_scopes(ops, choice_spec)):
            require_scope(identity.scopes, required_scope)
        evidence = ext_changes.verify_evidence(body.get("evidence"))
    except (ext_changes.ChangeError, _ManifestError) as exc:
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="change",
                retry_key=key,
                content_sha=content_sha,
                error=str(exc),
                create_review=False,
                expires_at=expiry,
                supersedes=supersedes,
                metadata={"stage": "validation"},
            ),
            True,
        )
    old_to_supersede = _validate_supersede(conn, identity.extension_id, supersedes)
    limit_reason = _limit_error(conn, identity)
    if limit_reason:
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="change",
                retry_key=key,
                content_sha=content_sha,
                error=limit_reason,
                create_review=False,
                expires_at=expiry,
                supersedes=supersedes,
                metadata={"refusal": "limit"},
            ),
            True,
        )
    # Duplicates of recorded actions are refused with the reason in the receipt.
    if not any(op.get("action_kind") == "$CHOICE" for op in ops):
        try:
            dup_reasons = ext_changes._recorded_duplicates(conn, ops, owner_value)
        except (ext_changes.ChangeError, CorporateActionError) as exc:
            return (
                _create_failed_receipt(
                    conn,
                    extension_id=identity.extension_id,
                    kind="change",
                    retry_key=key,
                    content_sha=content_sha,
                    error=str(exc),
                    create_review=False,
                    expires_at=expiry,
                    supersedes=supersedes,
                    metadata={"stage": "validation"},
                ),
                True,
            )
        if dup_reasons:
            return (
                _create_failed_receipt(
                    conn,
                    extension_id=identity.extension_id,
                    kind="change",
                    retry_key=key,
                    content_sha=content_sha,
                    error=" ".join(dup_reasons),
                    create_review=False,
                    expires_at=expiry,
                    supersedes=supersedes,
                    metadata={"stage": "duplicate"},
                ),
                True,
            )
    producer = {"id": identity.extension_id, "version": identity.version}
    ext_row = conn.execute(
        "SELECT name FROM extensions WHERE id = ?", (identity.extension_id,)
    ).fetchone()
    if ext_row is not None:
        producer["name"] = str(ext_row["name"])
    evidence.setdefault("producers", [])
    if producer not in evidence["producers"]:
        evidence["producers"].append(producer)
    signature = ext_changes.operations_signature(ops)
    choice_signature = json.dumps(choice_spec, sort_keys=True)
    pending_row = None
    for cand in conn.execute(
        "SELECT cs.* FROM change_sets cs JOIN review_items ri ON ri.receipt_id = cs.receipt_id "
        "WHERE cs.status = 'needs_review' AND ri.status IN ('needs_review', 'needs_info') "
        "ORDER BY cs.id"
    ):
        other_ops = loads(cand["operations"], [])
        if ext_changes.operations_signature(other_ops) != signature:
            continue
        if json.dumps(loads(cand["owner_choice"], None), sort_keys=True) != choice_signature:
            continue
        pending_row = cand
        break
    rid = _new_receipt_id()
    now = _now()
    if pending_row is not None:
        merged = loads(pending_row["evidence"], {})
        if not isinstance(merged, dict):
            merged = {}
        documents = list(merged.get("documents") or [])
        existing_docs = {
            (str(d.get("name") or ""), str(d.get("text") or ""))
            for d in documents
            if isinstance(d, dict)
        }
        for doc in evidence.get("documents", []):
            if (
                isinstance(doc, dict)
                and (str(doc.get("name") or ""), str(doc.get("text") or "")) not in existing_docs
            ):
                documents.append(doc)
                existing_docs.add((str(doc.get("name") or ""), str(doc.get("text") or "")))
        merged_quotes: list[dict[str, Any]] = []
        seen_quotes: set[tuple[str, str | None]] = set()
        for q in [*list(merged.get("quotes") or []), *evidence.get("quotes", [])]:
            if not isinstance(q, dict):
                continue
            key_q = (str(q.get("text") or ""), q.get("document"))
            if key_q in seen_quotes:
                continue
            seen_quotes.add(key_q)
            doc_name = q.get("document")
            candidates = [
                str(d.get("text") or "")
                for d in documents
                if isinstance(d, dict) and (not doc_name or d.get("name") == doc_name)
            ]
            merged_quotes.append(
                {
                    "text": key_q[0],
                    "document": doc_name,
                    "verified": any(key_q[0] in text for text in candidates),
                }
            )
        if not merged.get("source_url") and evidence.get("source_url"):
            merged["source_url"] = evidence["source_url"]
        if not merged.get("source_name") and evidence.get("source_name"):
            merged["source_name"] = evidence["source_name"]
        merged["documents"] = documents
        merged["quotes"] = merged_quotes
        producers = list(merged.get("producers") or [])
        for p in evidence.get("producers", []):
            if p not in producers:
                producers.append(p)
        merged["producers"] = producers
        merged["verified_against"] = "producer-supplied document"
        review_id = _change_set_review_id(conn, pending_row)
        with write_tx(conn):
            conn.execute(
                "UPDATE change_sets SET evidence = ?, updated_at = ? WHERE id = ?",
                (json.dumps(merged, sort_keys=True), now, int(pending_row["id"])),
            )
            _insert_receipt(
                conn,
                receipt_id=rid,
                extension_id=identity.extension_id,
                kind="change",
                retry_key=key,
                content_sha=content_sha,
                status="needs_review",
                detail="Merged with an existing proposal for the same action.",
                review_id=review_id,
                expires_at=expiry,
                supersedes=supersedes,
                metadata={"change_set_id": int(pending_row["id"]), "merged": True},
            )
            if old_to_supersede is not None:
                _withdraw_receipt_in_tx(
                    conn,
                    old_to_supersede,
                    superseded_by=rid,
                    detail="Superseded by a new submission.",
                )
        return receipt_dto(_receipt(conn, rid)), True

    # New proposal: validate with a simulation (rolled back) when no owner choice is pending.
    preview: dict[str, Any] = {
        "accounts": [],
        "warnings": [],
        "evidence_quotes": evidence.get("quotes", []),
    }
    generation = ""
    if choice_spec is not None and not owner_value:
        preview.update(
            {
                "requires_choice": True,
                "owner_choice": choice_spec,
                "accounts": [],
                "warnings": [],
            }
        )
    else:
        try:
            preview, generation = ext_changes.simulate_preview(
                conn, ops, owner_value, evidence=evidence
            )
        except (ext_changes.ChangeError, CorporateActionError, CorporateActionConflict) as exc:
            return (
                _create_failed_receipt(
                    conn,
                    extension_id=identity.extension_id,
                    kind="change",
                    retry_key=key,
                    content_sha=content_sha,
                    error=str(exc),
                    create_review=False,
                    expires_at=expiry,
                    supersedes=supersedes,
                    metadata={"stage": "validation"},
                ),
                True,
            )
    with write_tx(conn):
        if old_to_supersede is not None:
            _withdraw_receipt_in_tx(
                conn,
                old_to_supersede,
                superseded_by=rid,
                detail="Superseded by a new submission.",
            )
        cur = conn.execute(
            """
            INSERT INTO review_items (
                kind, status, origin, extension_id, receipt_id, summary, created_at, updated_at
            ) VALUES ('change_set', 'needs_review', 'extension', ?, ?, ?, ?, ?)
            """,
            (
                identity.extension_id,
                rid,
                json.dumps(
                    {
                        "parse_status": "ready",
                        "requires_choice": bool(choice_spec and not owner_value),
                    }
                ),
                now,
                now,
            ),
        )
        review_id = int(cur.lastrowid)
        cur2 = conn.execute(
            """
            INSERT INTO change_sets (
                extension_id, receipt_id, status, evidence, operations, owner_choice,
                owner_choice_value, preview, preview_generation, created_at, updated_at
            ) VALUES (?, ?, 'needs_review', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                identity.extension_id,
                rid,
                json.dumps(evidence, sort_keys=True),
                json.dumps(ops, sort_keys=True),
                json.dumps(choice_spec) if choice_spec is not None else None,
                owner_value,
                json.dumps(preview, sort_keys=True),
                generation,
                now,
                now,
            ),
        )
        cs_id = int(cur2.lastrowid)
        _insert_receipt(
            conn,
            receipt_id=rid,
            extension_id=identity.extension_id,
            kind="change",
            retry_key=key,
            content_sha=content_sha,
            status="needs_review",
            detail=(
                "Waiting in Inbox → To review for the owner's choice."
                if choice_spec and not owner_value
                else "Waiting in Inbox → To review."
            ),
            review_id=review_id,
            expires_at=expiry,
            supersedes=supersedes,
            metadata={"change_set_id": cs_id},
        )
    emit_event(
        conn,
        "change.proposed",
        extension_id=identity.extension_id,
        payload={"receipt_id": rid, "review_id": review_id, "change_set_id": cs_id},
    )
    return receipt_dto(_receipt(conn, rid)), True


class ChangeErrorLike(Exception):
    pass


def _change_preview_dto(conn: sqlite3.Connection, change_set: sqlite3.Row) -> dict[str, Any]:
    preview = loads(change_set["preview"], {})
    evidence = loads(change_set["evidence"], {})
    choice_spec = loads(change_set["owner_choice"], None)
    current = ext_changes.ledger_generation(conn)
    requires_choice = bool(choice_spec and not change_set["owner_choice_value"])
    stale = bool(
        change_set["status"] == "needs_review"
        and not requires_choice
        and str(change_set["preview_generation"] or "") != current
    )
    return {
        "change_set_id": int(change_set["id"]),
        "status": change_set["status"],
        "operations": loads(change_set["operations"], []),
        "evidence": evidence,
        "owner_choice": choice_spec,
        "owner_choice_value": change_set["owner_choice_value"],
        "requires_choice": requires_choice,
        "stale": stale,
        "preview": preview,
        "preview_generation": change_set["preview_generation"],
        "preview_revision": ext_changes.preview_revision(
            loads(change_set["operations"], []),
            change_set["owner_choice_value"],
            evidence,
            str(change_set["preview_generation"] or ""),
        ),
        "applied_ids": loads(change_set["applied_ids"], {}),
    }


def pending_review_index(conn: sqlite3.Connection) -> tuple[dict[int, int], dict[int, int]]:
    """Map instrument id and account id to the first pending To review item touching it."""
    instruments: dict[int, int] = {}
    accounts: dict[int, int] = {}
    rows = conn.execute(
        "SELECT id, kind, summary, receipt_id FROM review_items "
        "WHERE status IN ('needs_review', 'needs_info', 'failed', 'recovery') ORDER BY id"
    ).fetchall()
    for row in rows:
        rid = int(row["id"])
        summary = loads(row["summary"], {})
        if isinstance(summary, dict):
            for iid in summary.get("instrument_ids") or []:
                try:
                    instruments.setdefault(int(iid), rid)
                except (TypeError, ValueError):
                    pass
            for aid in summary.get("account_ids") or []:
                try:
                    accounts.setdefault(int(aid), rid)
                except (TypeError, ValueError):
                    pass
        if row["kind"] == "change_set":
            cs = _change_set_for_item(
                conn,
                conn.execute("SELECT * FROM review_items WHERE id = ?", (rid,)).fetchone(),
            )
            if cs is None:
                continue
            for op in loads(cs["operations"], []) or []:
                if not isinstance(op, dict):
                    continue
                for key in ("instrument_id", "old_instrument_id", "new_instrument_id"):
                    if op.get(key) is not None:
                        try:
                            instruments.setdefault(int(op[key]), rid)
                        except (TypeError, ValueError):
                            pass
                if op.get("account_id") is not None:
                    try:
                        accounts.setdefault(int(op["account_id"]), rid)
                    except (TypeError, ValueError):
                        pass
            for acc in loads(cs["preview"], {}).get("accounts", []) or []:
                if not isinstance(acc, dict):
                    continue
                for key, target in (("instrument_id", instruments), ("account_id", accounts)):
                    if acc.get(key) is not None:
                        try:
                            target.setdefault(int(acc[key]), rid)
                        except (TypeError, ValueError):
                            pass
    return instruments, accounts


def review_item_dto(conn: sqlite3.Connection, config: Config, item: sqlite3.Row) -> dict[str, Any]:
    summary = loads(item["summary"], {})
    if not isinstance(summary, dict):
        summary = {}
    # A restored commit receipt takes precedence over pending review state: if the receipt says
    # the item was already decided, the item follows it rather than offering it again.
    if (
        item["receipt_id"]
        and item["status"] in ("needs_review", "needs_info", "recovery")
        and _other_pending_receipts(conn, int(item["id"])) == 0
    ):
        receipt = conn.execute(
            "SELECT status FROM ext_receipts WHERE id = ?", (item["receipt_id"],)
        ).fetchone()
        if receipt is not None and receipt["status"] in (
            "applied",
            "rejected",
            "expired",
            "withdrawn",
            "undone",
        ):
            now = _now()
            with write_tx(conn):
                conn.execute(
                    "UPDATE review_items SET status = ?, updated_at = ? WHERE id = ?",
                    (receipt["status"], now, int(item["id"])),
                )
                if item["kind"] == "change_set":
                    conn.execute(
                        "UPDATE change_sets SET status = ?, updated_at = ? WHERE receipt_id = ? "
                        "AND status = 'needs_review'",
                        (receipt["status"], now, item["receipt_id"]),
                    )
            item = _review_row(conn, int(item["id"]))
    if item["kind"] == "statement" and item["status"] in ("needs_review", "needs_info"):
        sha = str(item["sha256"] or "")
        if sha and not staged_file_exists(config, sha):
            summary = {
                **summary,
                "parse_status": "recovery",
                "error": "The staged file is missing from disk.",
            }
            with write_tx(conn):
                conn.execute(
                    "UPDATE review_items SET status = 'recovery', summary = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(summary), _now(), int(item["id"])),
                )
            item = _review_row(conn, int(item["id"]))
    extension = get_extension(conn, str(item["extension_id"])) if item["extension_id"] else None
    change_info = None
    if item["kind"] == "change_set":
        cs = _change_set_for_item(conn, item)
        if cs is not None:
            change_info = _change_preview_dto(conn, cs)
    expired = bool(item["status"] == "expired")
    return {
        "id": int(item["id"]),
        "kind": item["kind"],
        "status": "expired" if expired else item["status"],
        "origin": item["origin"],
        "extension_id": item["extension_id"],
        "extension_name": extension["name"] if extension else "You",
        "extension_revoked": bool(extension and extension.get("revoked_at")),
        "receipt_id": item["receipt_id"],
        "filename": redact_text(str(item["filename"])) if item["filename"] else None,
        "sha256": item["sha256"],
        "source_kind": item["source_kind"],
        "summary": summary,
        "created_at": item["created_at"],
        "updated_at": item["updated_at"],
        "decided_at": item["decided_at"],
        "change": change_info,
    }


def list_review_items(
    conn: sqlite3.Connection,
    config: Config,
    *,
    include_history: bool = False,
    origin: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    expire_overdue(conn)
    cleanup_terminal_staged(conn, config)
    where = []
    params: list[object] = []
    if not include_history:
        where.append("status IN ('needs_review', 'needs_info', 'failed', 'recovery')")
    if origin:
        where.append("origin = ?")
        params.append(origin)
    sql = "SELECT * FROM review_items"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
    params.append(int(limit))
    rows = conn.execute(sql, params).fetchall()
    return [review_item_dto(conn, config, r) for r in rows]


def pending_review_count(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT count(*) FROM review_items WHERE status IN ('needs_review', 'needs_info', 'failed', 'recovery')"
    ).fetchone()
    return int(row[0])


def preview_statement_review_item(
    conn: sqlite3.Connection,
    config: Config,
    review_id: int,
    *,
    password: str | None = None,
    pan_confirmations: Mapping[str, str] | None = None,
    account_overrides: Mapping[str, int] | None = None,
    source_kind: str | None = None,
    mapping: Mapping[str, object] | None = None,
) -> tuple[ImportPreview, bytes, str, sqlite3.Row]:
    """Re-read a staged statement review item from durable bytes for the existing preview UI."""
    item = _review_row(conn, review_id)
    if item["kind"] != "statement":
        raise ReviewError("This review item is not a statement.")
    if item["status"] in ("applied", "rejected", "withdrawn", "expired", "undone"):
        raise ReviewError(f"This statement was already {item['status']}.")
    sha = str(item["sha256"] or "")
    try:
        raw = read_staged_bytes(config, sha, item["staged_path"])
    except StagingError as exc:
        with write_tx(conn):
            conn.execute(
                "UPDATE review_items SET status = 'recovery', updated_at = ? WHERE id = ?",
                (_now(), review_id),
            )
        raise ReviewError(str(exc)) from exc
    filename = str(item["filename"] or "upload.dat")
    kind_hint = source_kind or item["source_kind"]
    prev = preview_import_with_auto_unlock(
        conn,
        config,
        raw,
        filename,
        password=password,
        source_kind=kind_hint or None,
        force_reparse=False,
        pan_confirmations=pan_confirmations,
        account_overrides=account_overrides,
        mapping=mapping,
    )
    summary = _statement_preview_summary(prev, conn)
    summary["source_kind"] = prev.source_kind
    with write_tx(conn):
        conn.execute(
            "UPDATE review_items SET summary = ?, source_kind = ?, updated_at = ? WHERE id = ?",
            (json.dumps(summary), prev.source_kind, _now(), review_id),
        )
    return prev, raw, filename, _review_row(conn, review_id)


def save_statement_password_state(conn: sqlite3.Connection, review_id: int, error: str) -> None:
    item = _review_row(conn, review_id)
    summary = loads(item["summary"], {})
    if not isinstance(summary, dict):
        summary = {}
    summary.update({"parse_status": "needs_password", "error": error})
    with write_tx(conn):
        conn.execute(
            "UPDATE review_items SET summary = ?, status = 'needs_review', updated_at = ? WHERE id = ?",
            (json.dumps(summary), _now(), review_id),
        )


def refresh_change_preview(
    conn: sqlite3.Connection,
    config: Config,
    review_id: int,
    *,
    owner_choice_value: str | None = None,
) -> dict[str, Any]:
    item = _review_row(conn, review_id)
    if item["kind"] != "change_set":
        raise ReviewError("This review item is not a change proposal.")
    if item["status"] != "needs_review":
        raise ReviewError(f"This proposal is already {item['status']}.")
    cs = _change_set_for_item(conn, item)
    if cs is None:
        raise NotFound("Change proposal not found.")
    choice_spec = loads(cs["owner_choice"], None)
    value = cs["owner_choice_value"]
    if owner_choice_value is not None:
        candidate = str(owner_choice_value).strip().upper()
        if choice_spec is not None:
            allowed = {o["value"] for o in choice_spec["options"]}
            if candidate not in allowed:
                raise ReviewError("owner_choice_value must be one of the declared options.")
        value = candidate
    ops = loads(cs["operations"], [])
    evidence = loads(cs["evidence"], {})
    if choice_spec is not None and not value:
        preview = {
            "requires_choice": True,
            "owner_choice": choice_spec,
            "accounts": [],
            "warnings": [],
            "evidence_quotes": evidence.get("quotes", []),
        }
        generation = ""
    else:
        try:
            preview, generation = ext_changes.simulate_preview(conn, ops, value, evidence=evidence)
        except (ext_changes.ChangeError, CorporateActionError, CorporateActionConflict) as exc:
            raise ReviewError(str(exc)) from exc
    now = _now()
    with write_tx(conn):
        conn.execute(
            "UPDATE change_sets SET preview = ?, preview_generation = ?, owner_choice_value = ?, "
            "updated_at = ? WHERE id = ?",
            (json.dumps(preview, sort_keys=True), generation, value, now, int(cs["id"])),
        )
        summary = loads(item["summary"], {})
        if not isinstance(summary, dict):
            summary = {}
        summary["requires_choice"] = bool(choice_spec and not value)
        summary["parse_status"] = (
            "ready" if not summary.get("error") else summary.get("parse_status")
        )
        conn.execute(
            "UPDATE review_items SET summary = ?, status = 'needs_review', updated_at = ? WHERE id = ?",
            (json.dumps(summary), now, review_id),
        )
    cs = conn.execute("SELECT * FROM change_sets WHERE id = ?", (int(cs["id"]),)).fetchone()
    return _change_preview_dto(conn, cs)


def approve_change_item(
    conn: sqlite3.Connection,
    config: Config,
    review_id: int,
    *,
    owner_choice_value: str | None = None,
    expected_revision: str | None = None,
) -> dict[str, Any]:
    expire_overdue(conn)
    item = _review_row(conn, review_id)
    if item["kind"] != "change_set":
        raise ReviewError("Use the statement commit flow for a statement item.")
    if item["status"] != "needs_review":
        raise ReviewError(f"This proposal is already {item['status']}.")
    cs = _change_set_for_item(conn, item)
    if cs is None:
        raise NotFound("Change proposal not found.")
    if not expected_revision:
        raise ReviewError("preview_revision is required. Refresh the preview and try again.")
    stored_revision = ext_changes.preview_revision(
        loads(cs["operations"], []),
        cs["owner_choice_value"],
        loads(cs["evidence"], {}),
        str(cs["preview_generation"] or ""),
    )
    if expected_revision != stored_revision:
        raise StalePreviewError(
            "The preview changed since it was displayed. Refresh the preview before approving."
        )
    choice_spec = loads(cs["owner_choice"], None)
    value = cs["owner_choice_value"]
    if owner_choice_value is not None:
        candidate = str(owner_choice_value).strip().upper()
        if choice_spec is not None and candidate not in {
            o["value"] for o in choice_spec["options"]
        }:
            raise ReviewError("owner_choice_value must be one of the declared options.")
        if not value or candidate != str(value).upper():
            raise StalePreviewError(
                "The owner choice changed. Refresh the preview for this choice before approving."
            )
        value = candidate
    if choice_spec is not None and not value:
        raise ReviewError(f"Choose an answer first: {choice_spec.get('prompt', 'owner choice')}.")
    current = ext_changes.ledger_generation(conn)
    stored_generation = str(cs["preview_generation"] or "")
    if not stored_generation or stored_generation != current:
        raise StalePreviewError(
            "The ledger changed since this preview was made. Refresh the preview before approving."
        )
    with write_tx(conn):
        fresh = conn.execute("SELECT * FROM change_sets WHERE id = ?", (int(cs["id"]),)).fetchone()
        if fresh is None or str(fresh["status"]) != "needs_review":
            raise ReviewError("This proposal is no longer waiting for approval.")
        fresh_revision = ext_changes.preview_revision(
            loads(fresh["operations"], []),
            fresh["owner_choice_value"],
            loads(fresh["evidence"], {}),
            str(fresh["preview_generation"] or ""),
        )
        if fresh_revision != expected_revision:
            raise StalePreviewError(
                "The preview changed while approving. Refresh the preview before approving."
            )
        try:
            applied = ext_changes.apply_change_set_in_transaction(
                conn, int(fresh["id"]), expected_generation=current
            )
        except ext_changes.ChangeError as exc:
            if "ledger changed" in str(exc).lower():
                raise StalePreviewError(
                    "The ledger changed since this preview was made. Refresh the preview before approving."
                ) from exc
            raise ReviewError(str(exc)) from exc
        except (CorporateActionError, CorporateActionConflict) as exc:
            raise ReviewError(str(exc)) from exc
        now = _now()
        conn.execute(
            "UPDATE review_items SET status = 'applied', decided_at = ?, updated_at = ? WHERE id = ?",
            (now, now, review_id),
        )
        _update_receipts_for_review(
            conn,
            review_id,
            "applied",
            "Approved and applied as one change.",
        )
        emit_event(
            conn,
            "change.applied",
            extension_id=item["extension_id"],
            payload={"review_id": review_id, "change_set_id": int(cs["id"])},
        )
    return {
        "review_id": review_id,
        "change_set_id": int(cs["id"]),
        "status": "applied",
        "applied_ids": applied,
    }


def reject_items(
    conn: sqlite3.Connection, config: Config, review_ids: list[int], reason: str | None = None
) -> int:
    """Reject one or more review items (clean items can be rejected in bulk)."""
    expire_overdue(conn)
    now = _now()
    count = 0
    clean_reason = " ".join(str(reason or "").split())[:300] or None
    for rid in review_ids:
        item = _review_row(conn, rid)
        if item["status"] not in PENDING_REVIEW_STATUSES:
            raise ReviewError(f"Item #{rid} is already {item['status']}.")
        cs = _change_set_for_item(conn, item) if item["kind"] == "change_set" else None
        with write_tx(conn):
            cur = conn.execute(
                "UPDATE review_items SET status = 'rejected', decided_at = ?, updated_at = ? "
                "WHERE id = ? AND status IN ('needs_review', 'needs_info', 'failed', 'recovery')",
                (now, now, rid),
            )
            if cur.rowcount == 0:
                continue
            count += 1
            _update_receipts_for_review(
                conn, rid, "rejected", clean_reason or "Rejected by the owner."
            )
            conn.execute(
                "UPDATE ext_receipts SET error = COALESCE(?, error) WHERE review_id = ? "
                "AND status = 'rejected'",
                (clean_reason, rid),
            )
            if cs is not None:
                conn.execute(
                    "UPDATE change_sets SET status = 'rejected', decided_at = ?, updated_at = ? "
                    "WHERE id = ? AND status = 'needs_review'",
                    (now, now, int(cs["id"])),
                )
                emit_event(
                    conn,
                    "change.rejected",
                    extension_id=item["extension_id"],
                    payload={
                        "review_id": rid,
                        "change_set_id": int(cs["id"]),
                        "reason": clean_reason or "",
                    },
                )
            else:
                emit_event(
                    conn,
                    "file.rejected",
                    extension_id=item["extension_id"],
                    payload={"review_id": rid, "reason": clean_reason or ""},
                )
    cleanup_terminal_staged(conn, config)
    return count


def undo_applied_change(conn: sqlite3.Connection, config: Config, review_id: int) -> dict[str, Any]:
    item = _review_row(conn, review_id)
    if item["kind"] != "change_set":
        raise ReviewError("Only extension change proposals can be undone here.")
    if item["status"] != "applied":
        raise ReviewError(f"Only an applied change can be undone (this one is {item['status']}).")
    cs = _change_set_for_item(conn, item)
    if cs is None:
        raise NotFound("Change proposal not found.")
    with write_tx(conn):
        try:
            ext_changes.undo_change_set_in_transaction(conn, int(cs["id"]))
        except (ext_changes.ChangeError, CorporateActionError) as exc:
            raise ReviewError(str(exc)) from exc
        now = _now()
        conn.execute(
            "UPDATE review_items SET status = 'undone', updated_at = ? WHERE id = ?",
            (now, review_id),
        )
        conn.execute(
            "UPDATE ext_receipts SET status = 'undone', status_detail = ?, updated_at = ? "
            "WHERE review_id = ? AND status = 'applied'",
            ("Undone by the owner.", now, review_id),
        )
        emit_event(
            conn,
            "change.undone",
            extension_id=item["extension_id"],
            payload={"review_id": review_id, "change_set_id": int(cs["id"])},
        )
    return {"review_id": review_id, "change_set_id": int(cs["id"]), "status": "undone"}


def bulk_statement_preview(
    conn: sqlite3.Connection, config: Config, review_id: int
) -> tuple[ImportPreview, bytes]:
    """Server-side eligibility check shared by bulk approval and its UI rules."""
    item = _review_row(conn, review_id)
    if item["kind"] != "statement":
        raise ReviewError(f"Item #{review_id} is not a statement.")
    if item["status"] != "needs_review":
        raise ReviewError(f"Item #{review_id} is {item['status']} and cannot be approved.")
    summary = loads(item["summary"], {})
    if not isinstance(summary, dict) or summary.get("parse_status") != "ready":
        reason = (
            str(summary.get("error") or summary.get("parse_status") or "unknown state")
            if isinstance(summary, dict)
            else "unknown state"
        )
        raise ReviewError(f"Item #{review_id} is not ready: {reason}")
    if summary.get("clean") is not True:
        raise ReviewError(f"Item #{review_id} is not a clean statement.")
    prev, raw, _filename, _item = preview_statement_review_item(conn, config, review_id)
    if prev.export_archive is not None:
        raise ReviewError(f"Item #{review_id} is an archive and must be approved on its own.")
    fresh = _statement_preview_summary(prev, conn)
    if not fresh.get("clean") or fresh.get("parse_status") != "ready":
        raise ReviewError(f"Item #{review_id} still needs answers or has duplicates/conflicts.")
    return prev, raw


def bulk_change_revision(conn: sqlite3.Connection, review_id: int) -> str:
    """Server-side eligibility check for a bulk-approvable change; returns its preview revision."""
    item = _review_row(conn, review_id)
    if item["kind"] != "change_set":
        raise ReviewError(f"Item #{review_id} is not a change proposal.")
    if item["status"] != "needs_review":
        raise ReviewError(f"Item #{review_id} is {item['status']} and cannot be approved.")
    cs = _change_set_for_item(conn, item)
    if cs is None:
        raise NotFound("Change proposal not found.")
    dto = _change_preview_dto(conn, cs)
    if dto["requires_choice"]:
        raise ReviewError(f"Item #{review_id} still needs an owner choice.")
    if dto["stale"]:
        raise ReviewError(f"Item #{review_id} has a stale preview; refresh it before approving.")
    if dto["preview"].get("warnings"):
        raise ReviewError(f"Item #{review_id} has warnings and must be reviewed on its own.")
    quotes = dto["evidence"].get("quotes", []) if isinstance(dto["evidence"], dict) else []
    if any(not isinstance(q, dict) or q.get("verified") is not True for q in quotes):
        raise ReviewError(
            f"Item #{review_id} has unverified evidence and must be reviewed on its own."
        )
    return str(dto["preview_revision"])


def approve_statements_bulk(
    conn: sqlite3.Connection, config: Config, review_ids: list[int]
) -> dict[str, Any]:
    """Approve clean statement items in bulk (only items that parse clean with no questions)."""
    results = []
    for rid in review_ids:
        prev, raw = bulk_statement_preview(conn, config, rid)
        result = commit_import(conn, config, prev, raw, review_id=rid)
        results.append({"review_id": rid, "import_file_id": result.import_file_id})
    return {"approved": results}


def withdraw_receipt(
    conn: sqlite3.Connection, extension_id: str, receipt_id: str
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM ext_receipts WHERE id = ? AND extension_id = ?", (receipt_id, extension_id)
    ).fetchone()
    if row is None:
        raise NotFound("Receipt not found.")
    if row["status"] == "withdrawn":
        return receipt_dto(row)
    if row["status"] not in PENDING_RECEIPT_STATUSES:
        raise ReviewError(f"This submission is already {row['status']} and cannot be withdrawn.")
    with write_tx(conn):
        _withdraw_receipt_in_tx(conn, row)
    return receipt_dto(_receipt(conn, receipt_id))


@_serialized
def publish_report(
    conn: sqlite3.Connection,
    config: Config,
    identity: ExtensionIdentity,
    body: dict[str, Any],
    *,
    retry_key: str,
    expires_at: object = None,
) -> tuple[dict[str, Any], bool]:
    key = str(retry_key or "").strip()
    if not key or len(key) > 200:
        raise ReviewError("A retry_key is required (1-200 characters).")
    try:
        expiry = clean_expiry(expires_at if expires_at is not None else body.get("expires_at"))
    except ReviewError:
        expiry = None
    content_sha = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()
    existing = _existing_retry(conn, identity.extension_id, key, content_sha)
    if existing is not None:
        return existing, False
    link_receipt = body.get("link_receipt_id")
    if (
        link_receipt is not None
        and conn.execute(
            "SELECT 1 FROM ext_receipts WHERE id = ? AND extension_id = ?",
            (str(link_receipt), identity.extension_id),
        ).fetchone()
        is None
    ):
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="report",
                retry_key=key,
                content_sha=content_sha,
                error="link_receipt_id is not one of this extension's receipts.",
                create_review=False,
                expires_at=expiry,
            ),
            True,
        )
    limit = _limit_error(conn, identity)
    if limit:
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="report",
                retry_key=key,
                content_sha=content_sha,
                error=limit,
                create_review=False,
                expires_at=expiry,
                metadata={"refusal": "limit"},
            ),
            True,
        )
    rid = _new_receipt_id()
    now = _now()
    try:
        with write_tx(conn):
            conn.execute(
                """
                INSERT INTO ext_receipts (
                    id, extension_id, kind, retry_key, content_sha256, status, status_detail,
                    metadata, created_at, updated_at, expires_at
                ) VALUES (?, ?, 'report', ?, ?, 'applied', ?, '{}', ?, ?, ?)
                """,
                (rid, identity.extension_id, key, content_sha, "Published.", now, now, expiry),
            )
            report = ext_reports.create_report(
                conn, extension_id=identity.extension_id, receipt_id=rid, body=body
            )
    except (ext_reports.ReportError, ValueError) as exc:
        return (
            _create_failed_receipt(
                conn,
                extension_id=identity.extension_id,
                kind="report",
                retry_key=key,
                content_sha=content_sha,
                error=str(exc),
                create_review=False,
                expires_at=expiry,
            ),
            True,
        )
    receipt = receipt_dto(_receipt(conn, rid))
    receipt["report_id"] = report["id"]
    return receipt, True


def get_receipt(conn: sqlite3.Connection, extension_id: str, receipt_id: str) -> dict[str, Any]:
    expire_overdue(conn)
    row = conn.execute(
        "SELECT * FROM ext_receipts WHERE id = ? AND extension_id = ?", (receipt_id, extension_id)
    ).fetchone()
    if row is None:
        raise NotFound("Receipt not found.")
    dto = receipt_dto(row)
    if row["status"] == "failed":
        dto["reason"] = row["error"]
    return dto


def _event_visible(
    identity: ExtensionIdentity, event_type: str, payload: Mapping[str, Any]
) -> bool:
    scopes = identity.scopes
    if event_type.startswith("file.") or event_type.startswith("import."):
        return scope_granted(scopes, "submit:files") or scope_granted(scopes, "submit:statements")
    if event_type.startswith("change."):
        return any(
            scope_granted(scopes, f"propose:{k}") for k in ext_changes.SUPPORTED_OPERATION_KINDS
        ) or scope_granted(scopes, "propose:*")
    if event_type.startswith("settings."):
        return True
    if event_type == "reconcile.mismatch":
        if not scope_granted(scopes, "read:reconcile"):
            return False
        pan_id = payload.get("pan_id")
        if identity.allowed_pan_ids is not None and pan_id not in identity.allowed_pan_ids:
            return False
        return True
    if event_type.startswith("action."):
        return True
    return False


def _sync_reconcile_events(conn: sqlite3.Connection) -> None:
    """Record new reconcile mismatches as durable events without duplicating existing ones."""
    from chavanni.core.ledger.engine import compute_reconcile, load_ledger

    ledger = load_ledger(conn)
    rows = compute_reconcile(ledger)
    existing = {
        str(r["key"])
        for r in conn.execute(
            "SELECT json_extract(payload, '$.key') AS key FROM ext_events WHERE type = 'reconcile.mismatch'"
        )
    }
    new_events = []
    for r in rows:
        if r.status != "mismatch":
            continue
        key = f"{r.account_id}:{r.instrument_id}:{r.as_of.isoformat()}"
        if key in existing:
            continue
        account = ledger.accounts.get(r.account_id)
        new_events.append(
            (
                "reconcile.mismatch",
                json.dumps(
                    {
                        "key": key,
                        "pan_id": None,
                        "account_id": r.account_id,
                        "account_label": r.account_label,
                        "instrument_id": r.instrument_id,
                        "instrument_name": r.instrument_name,
                        "isin": r.isin,
                        "as_of": r.as_of.isoformat(),
                        "reported_units": f"{r.reported_units:.4f}",
                        "computed_units": f"{r.computed_units:.4f}",
                        "diff_units": f"{r.diff_units:.4f}",
                        "_owner_pan": account.owner_pan if account else None,
                    },
                    sort_keys=True,
                ),
                _now(),
            )
        )
    if new_events:
        pan_ids = {
            str(r["pan"]): str(r["pan_id"]) for r in conn.execute("SELECT pan, pan_id FROM pans")
        }
        with write_tx(conn):
            for etype, payload, created in new_events:
                data = json.loads(payload)
                owner = data.pop("_owner_pan", None)
                data["pan_id"] = pan_ids.get(str(owner)) if owner else None
                conn.execute(
                    "INSERT INTO ext_events (type, extension_id, payload, created_at) VALUES (?, NULL, ?, ?)",
                    (etype, json.dumps(data, sort_keys=True), created),
                )


def list_events(
    conn: sqlite3.Connection,
    identity: ExtensionIdentity,
    *,
    after: int = 0,
    limit: int = 200,
) -> dict[str, Any]:
    expire_overdue(conn)
    try:
        _sync_reconcile_events(conn)
    except Exception:  # noqa: BLE001 - event reads must still work if reconcile computation fails
        pass
    rows = conn.execute(
        "SELECT * FROM ext_events WHERE seq > ? AND (extension_id IS NULL OR extension_id = ?) "
        "ORDER BY seq ASC LIMIT ?",
        (int(after), identity.extension_id, int(min(max(limit, 1), 500))),
    ).fetchall()
    out = []
    next_cursor = int(after)
    for r in rows:
        next_cursor = max(next_cursor, int(r["seq"]))
        payload = loads(r["payload"], {})
        if not isinstance(payload, dict):
            payload = {}
        if not _event_visible(identity, str(r["type"]), payload):
            continue
        out.append(
            {
                "cursor": int(r["seq"]),
                "type": r["type"],
                "created_at": r["created_at"],
                "data": payload,
            }
        )
    return {"events": out, "next_cursor": next_cursor}


def register_report_receipt(conn: sqlite3.Connection, extension_id: str, receipt_id: str) -> None:
    _ = conn, extension_id, receipt_id


def resume_pending_parses(config: Config) -> int:
    """Process staged extension statements left unparsed by a crash/restart."""
    count = 0
    conn = connect_rw(config.db_path)
    try:
        rows = conn.execute(
            "SELECT r.id FROM review_items r JOIN ext_receipts e ON e.id = r.receipt_id "
            "WHERE r.kind = 'statement' AND r.origin = 'extension' "
            "AND r.status IN ('needs_review', 'needs_info', 'recovery') "
            "AND e.status = 'staged' ORDER BY r.id"
        ).fetchall()
        for row in rows:
            try:
                process_review_item(conn, config, int(row["id"]))
            except Exception as exc:  # noqa: BLE001 - keep going and show the failure
                fail_review_parse(conn, int(row["id"]), str(exc))
            count += 1
    finally:
        conn.close()
    return count


__all__ = [
    "ChangeErrorLike",
    "NotFound",
    "RetryKeyConflict",
    "ReviewError",
    "StalePreviewError",
    "approve_change_item",
    "approve_statements_bulk",
    "bulk_change_revision",
    "bulk_statement_preview",
    "clean_expiry",
    "expire_overdue",
    "get_receipt",
    "link_manual_preview",
    "list_events",
    "list_review_items",
    "mark_manual_commit",
    "pending_review_count",
    "preview_statement_review_item",
    "process_review_item",
    "publish_report",
    "receipt_dto",
    "refresh_change_preview",
    "reject_items",
    "review_item_dto",
    "save_statement_password_state",
    "stage_manual_preview",
    "submit_change",
    "submit_file",
    "submit_statement",
    "undo_applied_change",
    "withdraw_receipt",
    "resume_pending_parses",
]


@_serialized
def stage_manual_preview(
    conn: sqlite3.Connection,
    config: Config,
    raw: bytes,
    filename: str,
    *,
    source_kind: str | None = None,
    preview: ImportPreview | None = None,
) -> tuple[int, dict[str, Any]]:
    """Store bytes and create/refresh the review item under the staging lock."""
    staged = store_staged_bytes(config, raw, filename)
    return link_manual_preview(conn, config, staged, source_kind=source_kind, preview=preview)


def record_manual_staging(
    conn: sqlite3.Connection,
    config: Config,
    raw: bytes,
    filename: str,
    *,
    source_kind: str | None = None,
    preview: ImportPreview | None = None,
    parse_status: str | None = None,
    error: str | None = None,
) -> int | None:
    """Stage a manual upload durably and keep its To review item (even when parsing fails)."""
    try:
        review_id, summary = stage_manual_preview(
            conn, config, raw, filename, source_kind=source_kind, preview=preview
        )
    except StagingError:
        return None
    if parse_status is not None or error is not None:
        summary = dict(summary)
        if parse_status:
            summary["parse_status"] = parse_status
        if error:
            summary["error"] = redact_text(error)
        status = "needs_review" if parse_status == "needs_password" else "failed"
        if preview is not None and parse_status is None:
            status = "needs_review"
        with write_tx(conn):
            conn.execute(
                "UPDATE review_items SET summary = ?, status = ?, updated_at = ? WHERE id = ?",
                (json.dumps(summary), status, _now(), review_id),
            )
    return review_id


def mark_import_undone(conn: sqlite3.Connection, import_file_id: int) -> None:
    """When an owner undoes an import, reflect it on the extension receipt/review item."""
    now = _now()
    rows = conn.execute(
        "SELECT * FROM review_items WHERE kind = 'statement' AND status = 'applied'"
    ).fetchall()
    for item in rows:
        summary = loads(item["summary"], {})
        if not isinstance(summary, dict):
            continue
        if int(summary.get("import_file_id") or 0) != int(import_file_id):
            continue
        with write_tx(conn):
            conn.execute(
                "UPDATE review_items SET status = 'undone', updated_at = ? WHERE id = ?",
                (now, int(item["id"])),
            )
            conn.execute(
                "UPDATE ext_receipts SET status = 'undone', status_detail = ?, updated_at = ? "
                "WHERE review_id = ? AND status = 'applied'",
                (
                    f"Import #{import_file_id} was undone by the owner.",
                    now,
                    int(item["id"]),
                ),
            )
        emit_event(
            conn,
            "import.undone",
            extension_id=item["extension_id"],
            payload={"review_id": int(item["id"]), "import_file_id": int(import_file_id)},
        )
