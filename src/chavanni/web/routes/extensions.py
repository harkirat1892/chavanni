"""Extension contract HTTP routes plus owner UI routes for Connections and Inbox review."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import JSONResponse

from chavanni.core.config import Config
from chavanni.core.data_mode import DATA_MODE_HEADER, DataModeConflict
from chavanni.core.db.connect import connect_rw
from chavanni.core.extensions import actions as ext_actions
from chavanni.core.extensions import reports as ext_reports
from chavanni.core.extensions import review as ext_review
from chavanni.core.extensions import tokens as ext_tokens
from chavanni.core.extensions.features import EXTENSION_FEATURES
from chavanni.core.extensions.manifest import (
    ManifestError,
    manifest_canonical_hash,
    manifest_requires,
    manifest_update_diff,
    parse_manifest,
)
from chavanni.core.extensions.scopes import (
    CONTRACT_VERSION,
    PROPOSE_KINDS,
    SUPPORTED_CONTRACTS,
    normalize_scopes,
    require_scope,
)
from chavanni.core.extensions.tokens import ExtensionIdentity
from chavanni.core.ingest.models import IngestionError, PasswordRequiredError
from chavanni.core.ingest.pipeline.commit import commit_import
from chavanni.core.ingest.standard_statement import (
    statement_json_schema,
)
from chavanni.core.ledger.isin_history import link_resolution
from chavanni.core.log_redaction import redact_text
from chavanni.web.auth import require_full_session
from chavanni.web.routes.common import get_real_config

router = APIRouter()


def _require_scope(identity: ExtensionIdentity, required: str) -> None:
    try:
        require_scope(identity.scopes, required)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


JsonBody = Annotated[dict[str, Any] | None, Body()]

_MAX_FILE_BYTES = 50 * 1024 * 1024
_MCP_READ_TOOL_SCOPES = {
    "list_pans": "read:holdings",
    "get_overview": "read:holdings",
    "get_data_health": "read:holdings",
    "get_holdings": "read:holdings",
    "get_unmatched_sales": "read:holdings",
    "get_lots": "read:holdings",
    "get_look_through": "read:holdings",
    "list_events": "read:events",
    "get_reconcile_status": "read:reconcile",
    "get_job_status": "read:jobs",
    "get_realized_gains": "read:tax",
    "get_tax_harvesting": "read:tax",
    "get_income_summary": "read:tax",
}


@contextlib.contextmanager
def _real_db(request: Request):
    """The real installation database (extension tokens and extension API calls)."""
    cfg = get_real_config(request)
    conn = connect_rw(cfg.db_path)
    try:
        yield conn, cfg
    finally:
        conn.close()


@contextlib.contextmanager
def _active_db(request: Request):
    """The data set the owner's screen is showing (real or sample), like the other ledger routes."""
    controller = request.app.state.data_mode
    is_write = request.method.upper() not in ("GET", "HEAD", "OPTIONS")
    try:
        ctx = controller.pin(request.headers.get(DATA_MODE_HEADER), is_write=is_write)
    except DataModeConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    request.state.data_context = ctx
    conn = connect_rw(ctx.config.db_path)
    try:
        yield conn, ctx.config
    finally:
        conn.close()
        controller.unpin(ctx)
        if getattr(request.state, "data_context", None) is ctx:
            request.state.data_context = None


def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


def _ext_identity(request: Request, conn: sqlite3.Connection) -> ExtensionIdentity:
    contract = (request.headers.get("chavanni-contract") or "").strip()
    if not contract:
        raise HTTPException(
            status_code=400,
            detail=f"Chavanni-Contract header is required (supported: {CONTRACT_VERSION}).",
        )
    if contract not in SUPPORTED_CONTRACTS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported extension contract '{contract}'. This Chavanni supports "
                f"{CONTRACT_VERSION}; upgrade the extension or Chavanni."
            ),
        )
    ext_header = (request.headers.get("chavanni-extension") or "").strip()
    if not ext_header or "/" not in ext_header:
        raise HTTPException(
            status_code=400,
            detail="Chavanni-Extension header is required as '<id>/<version>'.",
        )
    claimed_id, claimed_version = ext_header.split("/", 1)
    token = _bearer(request)
    identity = ext_tokens.resolve_token(conn, token) if token else None
    if identity is None:
        raise HTTPException(
            status_code=401,
            detail=(
                "A valid extension Bearer token is required. It may be paused after a restore, "
                "revoked or expired; check Settings → Connections."
            ),
        )
    if claimed_id.strip() != identity.extension_id:
        raise HTTPException(
            status_code=403,
            detail="Chavanni-Extension does not match the token's extension.",
        )
    ext_tokens.touch_token(conn, identity, version_header=claimed_version)
    return identity


def _manifest_text_from_body(body: dict[str, Any], *, required: bool = True) -> str:
    text = body.get("manifest_toml")
    if body.get("manifest_base64"):
        import base64
        import binascii

        try:
            text = base64.b64decode(str(body["manifest_base64"])).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="Manifest is not valid base64 UTF-8."
            ) from exc
    if not text:
        if required:
            raise HTTPException(status_code=400, detail="Send the manifest as manifest_toml.")
        return ""
    return str(text)


def _manifest_preview_fields(manifest: Any) -> dict[str, Any]:
    return {
        "id": manifest.id,
        "version": manifest.version,
        "contract": manifest.contract,
        "requires": list(manifest.requires),
        "scopes": list(manifest.scopes),
        "settings": manifest.settings_schema,
        "actions": [a.as_dict() for a in manifest.actions],
        "limits": manifest.limits,
    }



def _schedule_parse(background: BackgroundTasks, cfg: Config, review_id: int | None) -> None:
    if review_id is None:
        return

    def _run() -> None:
        conn = connect_rw(cfg.db_path)
        try:
            ext_review.process_review_item(conn, cfg, review_id)
        except Exception as exc:  # noqa: BLE001 - record the failure on the item instead of hiding it
            try:
                ext_review.fail_review_parse(conn, review_id, str(exc))
            except Exception:  # noqa: BLE001
                pass
        finally:
            conn.close()

    background.add_task(_run)


# ---------------------------------------------------------------------------------------------
# Door 2 & 3: ingest, change, receipts, events, settings, actions
# ---------------------------------------------------------------------------------------------


@router.post("/api/ext/files", status_code=201, tags=["extensions"])
def ext_submit_file(
    request: Request,
    background: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    retry_key: Annotated[str | None, Form()] = None,
    expires_at: Annotated[str | None, Form()] = None,
    supersedes: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    with _real_db(request) as (conn, cfg):
        identity = _ext_identity(request, conn)
        _require_scope(identity, "submit:files")
        raw = file.file.read(_MAX_FILE_BYTES + 1)
        if len(raw) > _MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded statement exceeds 50 MB.")
        key = retry_key or request.headers.get("idempotency-key") or ""
        try:
            receipt, review_id, _created = ext_review.submit_file(
                conn,
                cfg,
                identity,
                raw,
                file.filename or "upload.dat",
                retry_key=key,
                content_type=file.content_type or "",
                expires_at=expires_at,
                supersedes=supersedes,
            )
        except ext_review.RetryKeyConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _schedule_parse(background, cfg, review_id)
        return receipt


@router.post("/api/ext/statements", status_code=201, tags=["extensions"])
def ext_submit_statement(
    request: Request,
    background: BackgroundTasks,
    body: JsonBody = None,
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, cfg):
        identity = _ext_identity(request, conn)
        _require_scope(identity, "submit:statements")
        retry_key = str(body.get("retry_key") or request.headers.get("idempotency-key") or "")
        expires_at = body.get("expires_at")
        supersedes = body.get("supersedes")
        statement = body.get("statement") if isinstance(body.get("statement"), dict) else {
            k: v for k, v in body.items() if k not in ("retry_key", "expires_at", "supersedes")
        }
        try:
            receipt, review_id, _created = ext_review.submit_statement(
                conn,
                cfg,
                identity,
                statement,
                retry_key=retry_key,
                expires_at=expires_at,
                supersedes=supersedes,
            )
        except ext_review.RetryKeyConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _schedule_parse(background, cfg, review_id)
        return receipt


@router.post("/api/ext/changes", status_code=201, tags=["extensions"])
def ext_submit_change(
    request: Request,
    body: JsonBody = None,
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, cfg):
        identity = _ext_identity(request, conn)
        raw_ops = body.get("operations") or []
        kinds: set[str] = set()
        if isinstance(raw_ops, list):
            for op in raw_ops:
                if isinstance(op, dict):
                    kind = str(op.get("kind") or "").strip().lower()
                    if kind == "isin_map":
                        kind = "isin_map"
                    kinds.add(kind)
        for kind in kinds:
            if kind not in PROPOSE_KINDS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unsupported change kind '{kind}'. Supported: {', '.join(PROPOSE_KINDS)}.",
                )
        key = str(body.get("retry_key") or request.headers.get("idempotency-key") or "")
        try:
            receipt, _created = ext_review.submit_change(
                conn,
                cfg,
                identity,
                body,
                retry_key=key,
                expires_at=body.get("expires_at"),
                supersedes=body.get("supersedes"),
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ext_review.RetryKeyConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return receipt


@router.post("/api/ext/reports", status_code=201, tags=["extensions"])
def ext_publish_report(
    request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, cfg):
        identity = _ext_identity(request, conn)
        _require_scope(identity, "publish:reports")
        key = str(body.get("retry_key") or request.headers.get("idempotency-key") or "")
        try:
            receipt, _created = ext_review.publish_report(
                conn,
                cfg,
                identity,
                body,
                retry_key=key,
                expires_at=body.get("expires_at"),
            )
        except ext_review.RetryKeyConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return receipt


@router.get("/api/ext/receipts/{receipt_id}", tags=["extensions"])
def ext_get_receipt(receipt_id: str, request: Request) -> dict[str, Any]:
    with _real_db(request) as (conn, _cfg):
        identity = _ext_identity(request, conn)
        try:
            return ext_review.get_receipt(conn, identity.extension_id, receipt_id)
        except ext_review.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/api/ext/receipts/{receipt_id}", tags=["extensions"])
def ext_withdraw_receipt(receipt_id: str, request: Request) -> dict[str, Any]:
    with _real_db(request) as (conn, _cfg):
        identity = _ext_identity(request, conn)
        try:
            result = ext_review.withdraw_receipt(conn, identity.extension_id, receipt_id)
            ext_review.cleanup_terminal_staged(conn, _cfg)
            return result
        except ext_review.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/ext/events", tags=["extensions"])
def ext_get_events(
    request: Request,
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    with _real_db(request) as (conn, _cfg):
        identity = _ext_identity(request, conn)
        return ext_review.list_events(conn, identity, after=after, limit=limit)


@router.get("/api/ext/settings", tags=["extensions"])
def ext_get_settings(request: Request) -> dict[str, Any]:
    with _real_db(request) as (conn, _cfg):
        identity = _ext_identity(request, conn)
        ext = ext_tokens.get_extension(conn, identity.extension_id) or {}
        return {
            "extension_id": identity.extension_id,
            "values": ext.get("settings_values") or {},
            "schema": ext.get("settings_schema") or {},
        }


@router.get("/api/ext/connection", tags=["extensions"])
def ext_get_connection(request: Request) -> dict[str, Any]:
    """Capabilities and this token's connection state (no setting values or secrets)."""
    with _real_db(request) as (conn, _cfg):
        identity = _ext_identity(request, conn)
        ext = ext_tokens.get_extension(conn, identity.extension_id) or {}
        manifest = ext.get("manifest") if isinstance(ext.get("manifest"), dict) else {}
        return {
            "extension_id": identity.extension_id,
            "type_id": str(ext.get("type_id") or identity.extension_id),
            "version": str(ext.get("version") or ""),
            "contract": str(manifest.get("contract") or ext.get("contract_version") or CONTRACT_VERSION),
            "contracts": sorted(SUPPORTED_CONTRACTS),
            "features": sorted(EXTENSION_FEATURES),
            "requires": manifest_requires(manifest),
            "manifest_sha256": manifest_canonical_hash(manifest),
            "requested_scopes": list(ext.get("requested_scopes") or []),
            "approved_scopes": list(ext.get("scopes") or []),
            "pending_scopes": list(ext.get("pending_scopes") or []),
            "actions": ext.get("actions") or [],
            "settings_schema": ext.get("settings_schema") or {},
            "limits": ext.get("limits") or {},
        }


@router.get("/api/ext/schema/statement", tags=["extensions"])
def ext_statement_schema(request: Request) -> dict[str, Any]:
    with _real_db(request) as (conn, _cfg):
        _ext_identity(request, conn)
    return statement_json_schema()


def _claim_action_once(cfg: Config, request: Request) -> dict[str, Any] | None:
    conn = connect_rw(cfg.db_path)
    try:
        identity = _ext_identity(request, conn)
        if identity.is_task:
            raise HTTPException(
                status_code=403,
                detail="A task-scoped token cannot long-poll for new actions.",
            )
        return ext_actions.claim_next_action(conn, identity)
    finally:
        conn.close()


@router.get("/api/ext/actions/next", tags=["extensions"])
async def ext_actions_next(
    request: Request, wait: float = Query(default=0.0, ge=0.0, le=30.0)
) -> dict[str, Any]:
    cfg = get_real_config(request)
    deadline = asyncio.get_running_loop().time() + float(wait)
    while True:
        claimed = await asyncio.to_thread(_claim_action_once, cfg, request)
        if claimed is not None:
            return {"invocation": claimed}
        if asyncio.get_running_loop().time() >= deadline:
            return {"invocation": None}
        await asyncio.sleep(0.25)


def _task_identity(request: Request, conn: sqlite3.Connection) -> ExtensionIdentity:
    identity = _ext_identity(request, conn)
    if not identity.is_task:
        raise HTTPException(
            status_code=403,
            detail="This call needs the task-scoped token returned when the action was claimed.",
        )
    return identity


@router.post("/api/ext/actions/{invocation_id}/progress", tags=["extensions"])
def ext_action_progress(
    invocation_id: str, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, _cfg):
        identity = _task_identity(request, conn)
        try:
            return ext_actions.update_progress(conn, identity, invocation_id, body)
        except ext_actions.ActionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/ext/actions/{invocation_id}/result", tags=["extensions"])
def ext_action_result(
    invocation_id: str, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, _cfg):
        identity = _task_identity(request, conn)
        try:
            return ext_actions.complete_action(conn, identity, invocation_id, body)
        except ext_actions.ActionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


# ---------------------------------------------------------------------------------------------
# Door 1: REST reads (same data as the MCP read tools) + instruments.held + prices
# ---------------------------------------------------------------------------------------------


def _allowed_pans(conn: sqlite3.Connection, identity: ExtensionIdentity) -> list[str] | None:
    if identity.allowed_pan_ids is None:
        return None
    wanted = set(identity.allowed_pan_ids)
    return [
        str(r["pan"])
        for r in conn.execute("SELECT pan, pan_id FROM pans")
        if str(r["pan_id"]) in wanted
    ]


def _held_instrument_ids(conn: sqlite3.Connection, pans: list[str] | None) -> list[int]:
    where = ""
    params: list[object] = []
    if pans is not None:
        if not pans:
            return []
        marks = ",".join("?" for _ in pans)
        where = f" AND a.owner_pan IN ({marks})"
        params = list(pans)
    ids = {
        int(r[0])
        for r in conn.execute(
            f"""
            SELECT DISTINCT le.instrument_id FROM ledger_events le
            JOIN accounts a ON a.id = le.account_id
            WHERE le.event_type != 'REVERSAL'
              AND NOT EXISTS (
                  SELECT 1 FROM ledger_events r WHERE r.event_type = 'REVERSAL'
                    AND r.related_event_id = le.id
              ){where}
            UNION
            SELECT DISTINCT s.instrument_id FROM statement_snapshots s
            JOIN accounts a ON a.id = s.account_id WHERE 1 = 1{where}
            """,
            (*params, *params),
        )
    }
    return sorted(ids)


def _read_instruments_held(conn: sqlite3.Connection, identity: ExtensionIdentity) -> list[dict]:
    pans = _allowed_pans(conn, identity)
    held_ids = set(_held_instrument_ids(conn, pans))
    resolution = link_resolution(conn)
    rows = conn.execute("SELECT * FROM instruments ORDER BY name, id").fetchall()
    by_id = {int(r["id"]): r for r in rows}
    grouped: dict[int, dict[str, Any]] = {}
    for iid in sorted(held_ids):
        survivor = resolution.survivor(iid)
        row = by_id.get(iid) or by_id.get(survivor)
        if row is None:
            continue
        entry = grouped.setdefault(
            survivor,
            {
                "instrument_id": survivor,
                "name": row["name"],
                "kind": row["kind"],
                "isin": None,
                "amfi_code": row["amfi_code"],
                "ticker": row["ticker"],
                "exchange": row["exchange"],
                "isins": [],
            },
        )
        group = resolution.group_of(iid)
        for member in group:
            mrow = by_id.get(member)
            if mrow is None or not mrow["isin"]:
                continue
            link = conn.execute(
                "SELECT changed_on FROM instrument_links WHERE old_instrument_id = ? "
                "AND new_instrument_id = ? AND undone_at IS NULL ORDER BY id DESC LIMIT 1",
                (member, survivor),
            ).fetchone()
            entry["isins"].append(
                {
                    "isin": mrow["isin"],
                    "current": member == survivor,
                    "changed_on": link["changed_on"] if link is not None else None,
                }
            )
            if member == survivor:
                entry["isin"] = mrow["isin"]
    out = []
    for entry in grouped.values():
        seen = set()
        uniq = []
        for item in sorted(
            entry["isins"], key=lambda x: (not x["current"], x.get("changed_on") or "")
        ):
            if item["isin"] in seen:
                continue
            seen.add(item["isin"])
            uniq.append(item)
        entry["isins"] = uniq
        out.append(entry)
    return out


def _read_prices(conn: sqlite3.Connection, identity: ExtensionIdentity) -> list[dict]:
    pans = _allowed_pans(conn, identity)
    held_ids = _held_instrument_ids(conn, pans)
    if not held_ids:
        return []
    resolution = link_resolution(conn)
    group_ids = sorted({i for iid in held_ids for i in resolution.group_of(iid)})
    marks = ",".join("?" for _ in group_ids)
    rows = conn.execute(
        f"""
        SELECT p.instrument_id, i.isin, i.ticker, i.exchange, i.name, p.as_of, p.source,
               p.price, p.prev_close, p.currency
        FROM prices p JOIN instruments i ON i.id = p.instrument_id
        WHERE p.instrument_id IN ({marks})
        ORDER BY p.as_of DESC, p.instrument_id, p.source
        """,
        tuple(group_ids),
    ).fetchall()
    return [
        {
            "instrument_id": resolution.survivor(int(r["instrument_id"])),
            "isin": r["isin"],
            "ticker": r["ticker"],
            "exchange": r["exchange"],
            "name": r["name"],
            "as_of": r["as_of"],
            "source": r["source"],
            "price": r["price"],
            "prev_close": r["prev_close"],
            "currency": r["currency"],
        }
        for r in rows
    ]


async def _call_mcp_read_tool(request: Request, tool: str, args: dict[str, Any], identity: ExtensionIdentity) -> Any:

    from mcp.server.mcpserver.exceptions import ToolError

    from chavanni.mcp.server import _TOKEN_SCOPE, TokenScope

    mcp = getattr(request.app.state, "mcp_server", None)
    if mcp is None:
        raise HTTPException(status_code=500, detail="MCP read service is not available.")
    reset = _TOKEN_SCOPE.set(
        TokenScope(allowed_pan_ids=identity.allowed_pan_ids)  # type: ignore[call-arg]
    )
    try:
        res = await mcp.call_tool(tool, args)
    except ToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        _TOKEN_SCOPE.reset(reset)
    sc = getattr(res, "structured_content", None)
    if isinstance(sc, dict) and "result" in sc:
        return sc["result"]
    for block in getattr(res, "content", None) or []:
        text = getattr(block, "text", None)
        if text:
            try:
                return json.loads(text)
            except (TypeError, ValueError):
                return text
    return sc


def _coerce_query_args(raw: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in raw.items():
        low = value.lower()
        if low in ("true", "false") and key not in ("pan", "fy", "bucket", "as_of", "period"):
            out[key] = low == "true"
        elif key in ("limit", "offset", "max_rows"):
            try:
                out[key] = int(value)
            except ValueError:
                out[key] = value
        elif key in ("include_rows", "include_history"):
            out[key] = low in ("1", "true", "yes")
        else:
            out[key] = value
    return out


async def _ext_read(request: Request, tool: str) -> Any:
    conn = connect_rw(get_real_config(request).db_path)
    try:
        identity = _ext_identity(request, conn)
        if tool == "instruments.held":
            _require_scope(identity, "read:instruments.held")
            return _read_instruments_held(conn, identity)
        if tool == "prices":
            _require_scope(identity, "read:prices")
            return _read_prices(conn, identity)
        required = _MCP_READ_TOOL_SCOPES.get(tool)
        if required is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"Unknown read tool '{tool}'. Available: {', '.join(sorted(_MCP_READ_TOOL_SCOPES))}, "
                    "instruments.held, prices."
                ),
            )
        _require_scope(identity, required)
        if request.method == "GET":
            args = _coerce_query_args(dict(request.query_params))
        else:
            try:
                body = await request.json()
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(status_code=400, detail="Send a JSON object of arguments.") from exc
            args = body if isinstance(body, dict) else {}
        return await _call_mcp_read_tool(request, tool, args, identity)
    finally:
        conn.close()


@router.get("/api/ext/read/{tool:path}", tags=["extensions"])
async def ext_read_get(tool: str, request: Request) -> Any:
    return await _ext_read(request, tool)


@router.post("/api/ext/read/{tool:path}", tags=["extensions"])
async def ext_read_post(tool: str, request: Request) -> Any:
    return await _ext_read(request, tool)


# ---------------------------------------------------------------------------------------------
# Owner session routes: Inbox → To review, cards, Settings → Connections
# ---------------------------------------------------------------------------------------------


@router.get("/api/inbox/review", tags=["extensions"])
def inbox_review_list(
    request: Request,
    include_history: bool = Query(default=False),
    origin: str | None = Query(default=None),
    kind: str | None = Query(default=None),
) -> dict[str, Any]:
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        items = ext_review.list_review_items(
            conn, cfg, include_history=include_history, origin=origin
        )
        if kind:
            items = [i for i in items if i["kind"] == kind]
        return {
            "items": items,
            "pending_count": ext_review.pending_review_count(conn),
        }


@router.get("/api/inbox/summary", tags=["extensions"])
def inbox_summary(request: Request) -> dict[str, Any]:
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        ext_review.expire_overdue(conn)
        return {
            "pending_count": ext_review.pending_review_count(conn),
            "items": ext_review.list_review_items(conn, cfg),
        }


@router.post("/api/inbox/review/{review_id}/preview", tags=["extensions"])
async def inbox_review_statement_preview(
    review_id: int,
    request: Request,
) -> Any:
    from chavanni.web.routes.imports import (
        _cache_preview_response,
        _known_pans,
        _preview_error,
        remember_preview_review,
    )

    raw_body = await request.body()
    data: dict[str, Any] = {}
    if raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
            if isinstance(parsed, dict):
                data = parsed
        except (UnicodeDecodeError, ValueError):
            data = {}
    from chavanni.web.routes.imports import (
        _parse_account_overrides,
        _parse_confirmations,
        _parse_form_object,
    )

    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        password = data.get("password") or None
        pan_confirmations: dict[str, str] | None = None
        account_overrides: dict[str, int] | None = None
        if isinstance(data.get("pan_confirmations"), dict):
            pan_confirmations = _parse_confirmations(
                json.dumps(data["pan_confirmations"])
            )
        if isinstance(data.get("account_overrides"), dict):
            account_overrides = _parse_account_overrides(
                json.dumps(data["account_overrides"])
            )
        mapping_raw = data.get("mapping")
        mapping: dict[str, object] | None = None
        if isinstance(mapping_raw, str) and mapping_raw:
            mapping = _parse_form_object(mapping_raw, "mapping")
        elif isinstance(mapping_raw, dict):
            mapping = {str(k): v for k, v in mapping_raw.items()}
        elif mapping_raw is not None:
            raise HTTPException(status_code=400, detail="mapping must be a JSON object.")
        source_kind = data.get("source_kind")
        if source_kind is not None and not isinstance(source_kind, str):
            raise HTTPException(status_code=400, detail="source_kind must be text.")
        try:
            prev, raw, _filename, _item = ext_review.preview_statement_review_item(
                conn,
                cfg,
                review_id,
                password=password,
                pan_confirmations=pan_confirmations,
                account_overrides=account_overrides,
                source_kind=source_kind or None,
                mapping=mapping,
            )
        except PasswordRequiredError as exc:
            ext_review.save_statement_password_state(conn, review_id, str(exc))
            raise HTTPException(status_code=400, detail={"code": "password_required", "message": str(exc)}) from exc
        except (IngestionError, ValueError) as exc:
            raise _preview_error(exc, _known_pans(conn)) from exc
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        resp = _cache_preview_response(prev, raw, request, known_pans=_known_pans(conn))
        remember_preview_review(resp.preview_token, review_id)
        return resp


@router.post("/api/inbox/review/{review_id}/refresh", tags=["extensions"])
def inbox_review_refresh(
    review_id: int, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        try:
            ext_review.refresh_change_preview(
                conn, cfg, review_id, owner_choice_value=body.get("owner_choice_value")
            )
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        item = ext_review.review_item_dto(conn, cfg, _review_item_row(conn, review_id))
        return item


def _review_item_row(conn: sqlite3.Connection, review_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM review_items WHERE id = ?", (review_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Review item not found.")
    return row


@router.post("/api/inbox/review/{review_id}/approve", tags=["extensions"])
def inbox_review_approve(
    review_id: int, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        item = _review_item_row(conn, review_id)
        if item["kind"] == "change_set":
            try:
                result = ext_review.approve_change_item(
                    conn,
                    cfg,
                    review_id,
                    owner_choice_value=body.get("owner_choice_value"),
                    expected_revision=body.get("preview_revision"),
                )
            except ext_review.StalePreviewError as exc:
                fresh = None
                try:
                    ext_review.refresh_change_preview(conn, cfg, review_id)
                    fresh = ext_review.review_item_dto(
                        conn, cfg, _review_item_row(conn, review_id)
                    )
                except Exception:  # noqa: BLE001
                    fresh = None
                return JSONResponse(
                    status_code=409,
                    content={"detail": str(exc), "stale": True, "item": fresh},
                )
            except ext_review.ReviewError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return result
        if body.get("preview_token"):
            raise HTTPException(
                status_code=400,
                detail="Commit statements with POST /api/imports/commit using the preview token.",
            )
        raise HTTPException(
            status_code=400,
            detail="Open a statement preview and press Approve there to commit it.",
        )


@router.post("/api/inbox/review/{review_id}/choice", tags=["extensions"])
def inbox_review_choice(
    review_id: int, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        try:
            ext_review.refresh_change_preview(
                conn, cfg, review_id, owner_choice_value=body.get("owner_choice_value")
            )
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return ext_review.review_item_dto(conn, cfg, _review_item_row(conn, review_id))


@router.post("/api/inbox/review/{review_id}/reject", tags=["extensions"])
def inbox_review_reject(
    review_id: int, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        try:
            ext_review.reject_items(conn, cfg, [review_id], body.get("reason"))
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"review_id": review_id, "status": "rejected"}


@router.post("/api/inbox/review/{review_id}/undo", tags=["extensions"])
def inbox_review_undo(review_id: int, request: Request) -> dict[str, Any]:
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        try:
            return ext_review.undo_applied_change(conn, cfg, review_id)
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/inbox/review/bulk-reject", tags=["extensions"])
def inbox_review_bulk_reject(
    request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        ids = body.get("ids") or []
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise HTTPException(status_code=400, detail="ids must be a list of item numbers.")
        try:
            count = ext_review.reject_items(conn, cfg, ids, body.get("reason"))
        except ext_review.ReviewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"rejected": count}


@router.post("/api/inbox/review/bulk-approve", tags=["extensions"])
def inbox_review_bulk_approve(
    request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        ids = body.get("ids") or []
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise HTTPException(status_code=400, detail="ids must be a list of item numbers.")
        revisions = body.get("revisions") or {}
        if not isinstance(revisions, dict):
            raise HTTPException(
                status_code=400, detail="revisions must map review ids to preview revisions."
            )
        approved: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        for rid in ids:
            row = conn.execute("SELECT * FROM review_items WHERE id = ?", (rid,)).fetchone()
            if row is None:
                errors.append({"id": rid, "error": "Item not found."})
                continue
            try:
                if row["kind"] == "change_set":
                    current_revision = ext_review.bulk_change_revision(conn, rid)
                    expected = revisions.get(str(rid)) or revisions.get(rid)
                    if expected is not None and str(expected) != current_revision:
                        raise ext_review.StalePreviewError(
                            "The preview changed since it was displayed. Refresh before approving."
                        )
                    res = ext_review.approve_change_item(
                        conn,
                        cfg,
                        rid,
                        expected_revision=str(expected or current_revision),
                    )
                    approved.append({"id": rid, "kind": "change_set", **res})
                else:
                    prev, raw = ext_review.bulk_statement_preview(conn, cfg, rid)
                    result = commit_import(conn, cfg, prev, raw, review_id=rid)
                    approved.append(
                        {"id": rid, "kind": "statement", "import_file_id": result.import_file_id}
                    )
            except ext_review.StalePreviewError as exc:
                errors.append({"id": rid, "error": str(exc), "stale": True})
            except (ext_review.ReviewError, IngestionError, ValueError, PermissionError) as exc:
                errors.append({"id": rid, "error": redact_text(str(exc))})
        return {"approved": approved, "errors": errors}


@router.get("/api/extension-cards", tags=["extensions"])
def extension_cards(
    request: Request,
    attach_type: str | None = Query(default=None),
    attach_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        cards = ext_reports.list_reports(conn, attach_type=attach_type, attach_id=attach_id)
        names = {
            str(r["id"]): str(r["name"]) for r in conn.execute("SELECT id, name FROM extensions")
        }
        for card in cards:
            card["extension_name"] = names.get(str(card["extension_id"]), card["extension_id"])
            card["review_id"] = None
            if card.get("link_receipt_id"):
                r = conn.execute(
                    "SELECT i.id FROM ext_receipts e JOIN review_items i ON i.id = e.review_id "
                    "WHERE e.id = ? AND i.status IN ('needs_review', 'needs_info', 'failed', 'recovery')",
                    (card["link_receipt_id"],),
                ).fetchone()
                card["review_id"] = int(r["id"]) if r is not None else None
        return cards


@router.post("/api/extension-cards/{card_id}/dismiss", tags=["extensions"])
def extension_card_dismiss(card_id: int, request: Request) -> dict[str, Any]:
    with _active_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        if not ext_reports.dismiss_report(conn, card_id):
            raise HTTPException(status_code=404, detail="Card not found.")
        return {"id": card_id, "dismissed": True}


@router.get("/api/settings/extensions", tags=["extensions"])
def settings_list_extensions(request: Request) -> dict[str, Any]:
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        exts = ext_tokens.list_extensions(conn)
        now = datetime.now(UTC)
        out = []
        for ext in exts:
            invocations = ext_actions.list_invocations(conn, ext["id"], limit=5)
            quiet = False
            interval = ext.get("expected_interval_hours")
            if interval and ext.get("last_seen_at") and ext.get("revoked_at") is None:
                try:
                    last = datetime.fromisoformat(str(ext["last_seen_at"]))
                    quiet = (now - last) > timedelta(hours=int(interval))
                except ValueError:
                    quiet = False
            ext["quiet"] = quiet
            ext["invocations"] = invocations
            ext["recent_activity"] = _recent_extension_activity(conn, ext["id"])
            out.append(ext)
        return {
            "extensions": out,
            "pending_count": ext_review.pending_review_count(conn),
        }


def _recent_extension_activity(conn: sqlite3.Connection, extension_id: str, limit: int = 8) -> list[dict]:
    rows = conn.execute(
        "SELECT id, kind, status, status_detail, created_at, updated_at FROM ext_receipts "
        "WHERE extension_id = ? ORDER BY created_at DESC LIMIT ?",
        (extension_id, limit),
    ).fetchall()
    return [
        {
            "receipt_id": r["id"],
            "kind": r["kind"],
            "status": r["status"],
            "detail": r["status_detail"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]


@router.post("/api/settings/extensions/preview-manifest", tags=["extensions"])
def settings_preview_manifest(
    request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        text = _manifest_text_from_body(body)
        try:
            manifest = parse_manifest(text)
        except ManifestError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _manifest_preview_fields(manifest)


@router.post("/api/settings/extensions", tags=["extensions"])
def settings_create_extension(
    request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        name = body.get("name") or ""
        source_extension_id = body.get("source_extension_id") or body.get("clone_from")
        new_instance = bool(body.get("new_instance")) or bool(source_extension_id)
        manifest_toml = body.get("manifest_toml")
        manifest_text = manifest_toml if not source_extension_id else None
        if body.get("manifest_base64") and not source_extension_id:
            import base64

            try:
                manifest_text = base64.b64decode(str(body["manifest_base64"])).decode("utf-8")
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(status_code=400, detail="Manifest is not valid base64 UTF-8.") from exc
        manifest_preview = None
        if manifest_text:
            try:
                parsed = parse_manifest(str(manifest_text))
                manifest_preview = parsed
            except ManifestError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not name and manifest_preview is not None:
            name = manifest_preview.id
        if not name and source_extension_id:
            source = ext_tokens.get_extension(conn, str(source_extension_id))
            if source is not None:
                name = f"{source['name']} instance"
        if not name:
            raise HTTPException(status_code=404 if source_extension_id else 400, detail="Give the extension a name or manifest." if not source_extension_id else "Source extension not found.")
        approved = body.get("scopes")
        if approved is None:
            approved = None  # register_extension defaults to all requested scopes
        else:
            try:
                approved = normalize_scopes(approved)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        expires_at = None
        if body.get("expires_in_days") not in (None, "", 0):
            try:
                days = int(body["expires_in_days"])
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="expires_in_days must be whole.") from exc
            if not 1 <= days <= 3650:
                raise HTTPException(status_code=400, detail="expires_in_days must be 1-3650.")
            expires_at = datetime.now(UTC) + timedelta(days=days)
        try:
            ext, token_id, raw_token = ext_tokens.register_extension(
                conn,
                name=str(name),
                label=body.get("label"),
                manifest_toml=str(manifest_text) if manifest_text else None,
                approved_scopes=approved,
                trust_level=str(body.get("trust_level") or "review"),
                expires_at=expires_at,
                allowed_pan_ids=body.get("pan_ids"),
                pan_ids_provided="pan_ids" in body,
                settings_values=body.get("settings_values") or None,
                expected_interval_hours=body.get("expected_interval_hours"),
                new_instance=new_instance,
                source_extension_id=str(source_extension_id) if source_extension_id else None,
                reconnect_id=str(body.get("reconnect_id") or body.get("reconnect_instance_id") or "")
                or None,
            )
        except (ManifestError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "extension": ext,
            "token_id": token_id,
            "token": raw_token,
            "token_prefix": raw_token[:12],
            "expires_at": expires_at.isoformat() if expires_at else None,
        }


@router.post("/api/settings/extensions/{extension_id}/instances", tags=["extensions"])
def settings_add_extension_instance(
    extension_id: str, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    """Add another independent instance of an existing extension type."""
    body = body or {}
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        source = ext_tokens.get_extension(conn, extension_id)
        if source is None:
            raise HTTPException(status_code=404, detail="Extension not found.")
        name = str(body.get("name") or f"{source['name']} instance").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Give this instance a name.")
        approved = body.get("scopes")
        if approved is not None:
            try:
                approved = normalize_scopes(approved)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        expires_at = None
        if body.get("expires_in_days") not in (None, "", 0):
            try:
                days = int(body["expires_in_days"])
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="expires_in_days must be whole.") from exc
            if not 1 <= days <= 3650:
                raise HTTPException(status_code=400, detail="expires_in_days must be 1-3650.")
            expires_at = datetime.now(UTC) + timedelta(days=days)
        try:
            ext, token_id, raw_token = ext_tokens.register_extension(
                conn,
                name=name,
                label=body.get("label") or f"{name} instance",
                approved_scopes=approved,
                trust_level=str(body.get("trust_level") or "review"),
                expires_at=expires_at,
                allowed_pan_ids=body.get("pan_ids"),
                pan_ids_provided="pan_ids" in body,
                settings_values=body.get("settings_values") or None,
                expected_interval_hours=body.get("expected_interval_hours"),
                new_instance=True,
                source_extension_id=extension_id,
            )
        except (ManifestError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "extension": ext,
            "token_id": token_id,
            "token": raw_token,
            "token_prefix": raw_token[:12],
            "expires_at": expires_at.isoformat() if expires_at else None,
        }


@router.post("/api/settings/extensions/{extension_id}/manifest/preview", tags=["extensions"])
def settings_preview_extension_manifest(
    extension_id: str, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        ext = ext_tokens.get_extension(conn, extension_id)
        if ext is None:
            raise HTTPException(status_code=404, detail="Extension not found.")
        text = _manifest_text_from_body(body)
        try:
            manifest = parse_manifest(text)
        except ManifestError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        type_id = str(ext.get("type_id") or ext.get("id") or extension_id)
        if manifest.id != type_id:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"This manifest is for '{manifest.id}', but this connection's type is "
                    f"'{type_id}'. Keep the same type id."
                ),
            )
        current = ext.get("manifest") if isinstance(ext.get("manifest"), dict) else {}
        result = manifest_update_diff(current, manifest)
        return {
            **_manifest_preview_fields(manifest),
            "current_version": str(ext.get("version") or ""),
            "manifest_sha256": manifest_canonical_hash(manifest),
            "current_manifest_sha256": manifest_canonical_hash(current),
            "changed": result["changed"],
            "diff": result["diff"],
            "warnings": result["warnings"],
        }


@router.get("/api/settings/extensions/{extension_id}/manifest-history", tags=["extensions"])
def settings_manifest_history(
    extension_id: str, request: Request
) -> dict[str, Any]:
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        try:
            return ext_tokens.list_manifest_history(conn, extension_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/api/settings/extensions/{extension_id}/manifest", tags=["extensions"])
def settings_update_manifest(
    extension_id: str, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        text = _manifest_text_from_body(body)
        expected = body.get("expected_manifest_sha256")
        if expected is not None and not isinstance(expected, str):
            raise HTTPException(
                status_code=400, detail="expected_manifest_sha256 must be text."
            )
        try:
            ext = ext_tokens.update_manifest(
                conn,
                extension_id,
                text,
                expected_manifest_sha256=expected,
            )
        except ext_tokens.ManifestUpdateConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (ManifestError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return ext


@router.patch("/api/settings/extensions/{extension_id}", tags=["extensions"])
def settings_update_extension(
    extension_id: str, request: Request, body: JsonBody = None
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        try:
            ext = ext_tokens.update_extension(
                conn,
                extension_id,
                name=body.get("name"),
                approved_scopes=body.get("scopes"),
                trust_level=body.get("trust_level"),
                settings_values=body.get("settings_values"),
                expected_interval_hours=body.get("expected_interval_hours"),
                clear_expected_interval=bool(body.get("clear_expected_interval")),
            )
        except (ValueError, ManifestError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return ext


@router.post("/api/settings/extensions/{extension_id}/resume", tags=["extensions"])
def settings_resume_extension(extension_id: str, request: Request) -> dict[str, Any]:
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        ext = ext_tokens.resume_extension(conn, extension_id)
        if not ext:
            raise HTTPException(status_code=404, detail="Extension not found.")
        return ext


@router.delete("/api/settings/extensions/{extension_id}", tags=["extensions"])
def settings_revoke_extension(extension_id: str, request: Request) -> dict[str, Any]:
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        if not ext_tokens.revoke_extension(conn, extension_id):
            raise HTTPException(status_code=404, detail="Active extension not found.")
        return {"revoked": True, "id": extension_id}


@router.delete("/api/settings/extensions/{extension_id}/tokens/{token_id}", tags=["extensions"])
def settings_revoke_extension_token(
    extension_id: str, token_id: int, request: Request
) -> dict[str, Any]:
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        row = conn.execute(
            "SELECT id FROM extension_tokens WHERE id = ? AND extension_id = ?",
            (token_id, extension_id),
        ).fetchone()
        if row is None or not ext_tokens.revoke_token(conn, token_id):
            raise HTTPException(status_code=404, detail="Active token not found.")
        return {"revoked": True, "id": token_id}


@router.post("/api/settings/extensions/{extension_id}/actions/{action_id}", tags=["extensions"])
def settings_invoke_action(
    extension_id: str,
    action_id: str,
    request: Request,
    body: JsonBody = None,
) -> dict[str, Any]:
    body = body or {}
    with _real_db(request) as (conn, cfg):
        require_full_session(request, conn, cfg)
        try:
            return ext_actions.invoke_action(
                conn, extension_id, action_id, body.get("parameters")
            )
        except ext_actions.ActionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


__all__ = ["router"]
