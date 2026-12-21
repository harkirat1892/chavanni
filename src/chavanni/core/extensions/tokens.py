"""Extension registrations, tokens, scopes and task-scoped tokens (#204/#2)."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from chavanni.core.db.connect import write_tx
from chavanni.core.extensions.manifest import (
    DEFAULT_LIMITS,
    ManifestError,
    manifest_canonical_hash,
    manifests_equal,
    parse_manifest,
    validate_settings_values,
)
from chavanni.core.extensions.scopes import (
    CONTRACT_VERSION,
    normalize_scopes,
    scope_granted,
)

TRUST_LEVELS = ("review", "auto_clean", "never_auto")


class ManifestUpdateConflict(ValueError):
    """The manifest changed after preview; the owner must review it again."""
TOKEN_PREFIX = "chv_"
TASK_TOKEN_PREFIX = "cht_"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _json(value: object) -> str:
    return json.dumps(value, separators=(",", ":"))


def loads(text: object, default: object) -> object:
    if text is None or text == "":
        return default
    try:
        return json.loads(str(text))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True, slots=True)
class ExtensionIdentity:
    """The authenticated caller for one API call."""

    token_id: int | None
    extension_id: str
    version: str
    scopes: tuple[str, ...]
    allowed_pan_ids: tuple[str, ...] | None
    trust_level: str
    task_invocation_id: str | None = None

    @property
    def is_task(self) -> bool:
        return self.task_invocation_id is not None


def _validate_pan_ids(conn: sqlite3.Connection, pan_ids: Sequence[str] | None) -> str | None:
    if pan_ids is None:
        return None
    wanted = list(dict.fromkeys(str(p) for p in pan_ids))
    if not wanted:
        raise ValueError("A PAN limit must name at least one PAN; leave it out to allow all PANs.")
    known = {str(r["pan_id"]) for r in conn.execute("SELECT pan_id FROM pans")}
    unknown = [p for p in wanted if p not in known]
    if unknown:
        raise ValueError("Unknown PAN id in the token's PAN limit.")
    return _json(wanted)


def _clean_id(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", text.strip().lower()).strip("-._")
    return cleaned[:48] or f"ext-{secrets.token_hex(4)}"


def _allocate_instance_id(
    conn: sqlite3.Connection, type_id: str, *, allow_primary: bool = True
) -> str:
    """Allocate a unique instance id for type_id inside the caller's write transaction."""
    if allow_primary and conn.execute(
        "SELECT 1 FROM extensions WHERE id = ?", (type_id,)
    ).fetchone() is None:
        return type_id
    n = 2
    while conn.execute(
        "SELECT 1 FROM extensions WHERE id = ?", (f"{type_id}-{n}",)
    ).fetchone() is not None:
        n += 1
    candidate = f"{type_id}-{n}"
    while len(candidate) > 72:
        type_id = type_id[:-1]
        candidate = f"{type_id}-{n}"
    return candidate


def _default_pan_ids_for(conn: sqlite3.Connection, extension_id: str) -> object:
    row = conn.execute(
        "SELECT allowed_pan_ids FROM extension_tokens WHERE extension_id = ? "
        "ORDER BY CASE WHEN revoked_at IS NULL THEN 0 ELSE 1 END, id DESC LIMIT 1",
        (extension_id,),
    ).fetchone()
    if row is None or row["allowed_pan_ids"] is None:
        return None
    return loads(row["allowed_pan_ids"], None)


def register_extension(
    conn: sqlite3.Connection,
    *,
    name: str,
    label: str | None = None,
    manifest_toml: str | None = None,
    approved_scopes: Sequence[str] | None = None,
    trust_level: str = "review",
    expires_at: datetime | None = None,
    allowed_pan_ids: Sequence[str] | None = None,
    pan_ids_provided: bool = False,
    settings_values: Mapping[str, object] | None = None,
    expected_interval_hours: int | None = None,
    new_instance: bool = False,
    source_extension_id: str | None = None,
    reconnect_id: str | None = None,
) -> tuple[dict[str, Any], int, str]:
    """Register an extension instance and create its token.

    `extensions.id` is the instance identity. A manifest's id is the shared extension type
    (`type_id`). Additional instances of an existing type require `new_instance=True`; the
    instance id is allocated server-side inside the write transaction. `source_extension_id`
    clones the installed type metadata for an additional instance; `reconnect_id` reuses one
    explicit revoked instance only.
    """
    clean_name = " ".join(str(name or "").split())[:200]
    if not clean_name:
        raise ManifestError("Give the extension a name or include an id in its manifest.")
    if trust_level not in TRUST_LEVELS:
        raise ManifestError("trust_level must be 'review', 'auto_clean' or 'never_auto'.")
    if expected_interval_hours is not None:
        if not 1 <= int(expected_interval_hours) <= 24 * 365:
            raise ManifestError("Expected interval must be between 1 and 8760 hours.")
    if expires_at is not None and expires_at.tzinfo is None:
        raise ValueError("expires_at must be timezone-aware.")
    if reconnect_id and not manifest_toml:
        raise ManifestError("Send the manifest to reconnect this instance.")
    if reconnect_id and source_extension_id:
        raise ManifestError("Reconnect the exact instance instead of cloning another.")
    parsed_manifest = parse_manifest(manifest_toml) if manifest_toml else None
    now = _now()
    raw_token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    prefix = raw_token[:12]
    token_label = " ".join(str(label or clean_name).split())[:200]
    manifest_toml_text: str | None = None
    with write_tx(conn):
        source_row: sqlite3.Row | None = None
        old_row: sqlite3.Row | None = None
        reconnecting = False
        if reconnect_id:
            if new_instance:
                raise ManifestError("Reconnect the exact instance instead of adding a new one.")
            old_row = conn.execute(
                "SELECT * FROM extensions WHERE id = ?", (str(reconnect_id),)
            ).fetchone()
            if old_row is None:
                raise ManifestError(f"Extension instance '{reconnect_id}' was not found.")
            if old_row["revoked_at"] is None:
                raise ManifestError(
                    f"Extension instance '{reconnect_id}' is already connected."
                )
            assert parsed_manifest is not None
            manifest_toml_text = str(manifest_toml)
            type_id = str(old_row["type_id"] or old_row["id"])
            manifest = parsed_manifest
            if manifest.id != type_id:
                raise ManifestError(
                    f"Manifest '{manifest.id}' does not match instance type '{type_id}'."
                )
            version = manifest.version
            requested = list(manifest.scopes)
            schema = manifest.settings_schema
            actions = [a.as_dict() for a in manifest.actions]
            limits = manifest.limits
            raw_manifest = manifest.as_dict()
            contract_version = CONTRACT_VERSION
            if (
                str(old_row["version"]) != version
                or not manifests_equal(loads(old_row["manifest_json"], {}), raw_manifest)
            ):
                raise ManifestError(
                    "This manifest revision differs from the revoked instance's manifest. "
                    "Update the manifest first, then reconnect."
                )
            ext_id = str(reconnect_id)
            reconnecting = True
        elif source_extension_id:
            new_instance = True
            source_row = conn.execute(
                "SELECT * FROM extensions WHERE id = ?", (source_extension_id,)
            ).fetchone()
            if source_row is None:
                raise ManifestError(f"Extension '{source_extension_id}' was not found.")
            type_id = str(source_row["type_id"] or source_row["id"])
            source_toml = source_row["manifest_toml"]
            manifest_toml_text = str(source_toml) if source_toml is not None else None
            version = str(source_row["version"])
            requested = [str(x) for x in loads(source_row["requested_scopes"], [])]
            schema = loads(source_row["settings_schema"], {})
            actions = loads(source_row["actions_json"], [])
            limits = loads(source_row["limits_json"], {})
            raw_manifest = loads(source_row["manifest_json"], {})
            contract_version = str(source_row["contract_version"] or CONTRACT_VERSION)
            siblings = conn.execute(
                "SELECT id, version, manifest_json FROM extensions WHERE type_id = ?",
                (type_id,),
            ).fetchall()
            if any(
                str(r["version"]) != version
                or not manifests_equal(loads(r["manifest_json"], {}), raw_manifest)
                for r in siblings
            ):
                raise ManifestError(
                    f"Instances of '{type_id}' have different manifest revisions. "
                    "Update the manifest for that extension first."
                )
            ext_id = _allocate_instance_id(conn, type_id)
        elif parsed_manifest is not None:
            manifest = parsed_manifest
            manifest_toml_text = str(manifest_toml)
            type_id = manifest.id
            version = manifest.version
            requested = list(manifest.scopes)
            schema = manifest.settings_schema
            actions = [a.as_dict() for a in manifest.actions]
            limits = manifest.limits
            raw_manifest = manifest.as_dict()
            contract_version = CONTRACT_VERSION
            sibling = conn.execute(
                "SELECT * FROM extensions WHERE type_id = ? ORDER BY id LIMIT 1",
                (type_id,),
            ).fetchone()
            if sibling is not None and (
                str(sibling["version"]) != version
                or not manifests_equal(loads(sibling["manifest_json"], {}), raw_manifest)
            ):
                raise ManifestError(
                    f"An instance of '{type_id}' already uses a different manifest revision. "
                    "Update the manifest for that extension first, then add another instance."
                )
            id_row = conn.execute(
                "SELECT * FROM extensions WHERE id = ?", (type_id,)
            ).fetchone()
            same_type = (
                id_row
                if id_row is not None
                and str(id_row["type_id"] or id_row["id"]) == type_id
                else None
            )
            if new_instance:
                ext_id = _allocate_instance_id(conn, type_id)
            elif same_type is not None and same_type["revoked_at"] is None:
                raise ManifestError(
                    f"An extension with id '{type_id}' is already connected. Revoke it first, "
                    "or add another instance."
                )
            elif same_type is not None and same_type["revoked_at"] is not None:
                ext_id = type_id
                reconnecting = True
                old_row = same_type
            else:
                if sibling is not None and not new_instance:
                    raise ManifestError(
                        f"An extension of type '{type_id}' already exists, but its instance id "
                        "is not the plain type id. Use new_instance=True or reconnect_id to be "
                        "explicit."
                    )
                # No existing instance of this type; a different type may already occupy the
                # natural id, in which case allocate a suffixed instance id.
                ext_id = _allocate_instance_id(conn, type_id)
        else:
            base = _clean_id(name)
            ext_id = _allocate_instance_id(conn, base, allow_primary=True)
            type_id = ext_id
            version = "0.1.0"
            requested = normalize_scopes(approved_scopes or [])
            schema = {}
            actions = []
            limits = dict(DEFAULT_LIMITS)
            raw_manifest = {}
            contract_version = CONTRACT_VERSION
        preset_fallback = old_row if old_row is not None else source_row
        if approved_scopes is None:
            if preset_fallback is not None:
                preset_scopes = {str(s) for s in loads(preset_fallback["scopes"], [])}
                approved = [s for s in requested if s in preset_scopes]
            else:
                approved = list(requested)
        else:
            approved = [
                s for s in normalize_scopes(approved_scopes) if s in set(requested)
            ]
        values = validate_settings_values(schema, dict(settings_values or {}))
        if pan_ids_provided:
            # An explicit empty list/null means all PANs, even for a clone/reconnect.
            if allowed_pan_ids is not None:
                if (
                    isinstance(allowed_pan_ids, (str, bytes))
                    or not isinstance(allowed_pan_ids, Sequence)
                    or not all(isinstance(x, str) for x in allowed_pan_ids)
                ):
                    raise ValueError(
                        "pan_ids must be null (all PANs) or a list of PAN ids."
                    )
            pan_json = (
                _validate_pan_ids(conn, allowed_pan_ids)
                if allowed_pan_ids
                else None
            )
        elif allowed_pan_ids is None and preset_fallback is not None:
            pan_source = _default_pan_ids_for(conn, str(preset_fallback["id"]))
            pan_json = _validate_pan_ids(conn, pan_source)
        else:
            pan_json = _validate_pan_ids(conn, allowed_pan_ids)
        if not reconnecting:
            if conn.execute("SELECT 1 FROM extensions WHERE id = ?", (ext_id,)).fetchone() is not None:
                raise ManifestError(f"An extension with id '{ext_id}' is already connected.")
            conn.execute(
                """
                INSERT INTO extensions (
                    id, type_id, name, version, contract_version, manifest_json, manifest_toml,
                    requested_scopes, scopes, trust_level, settings_schema, settings_values,
                    actions_json, limits_json, expected_interval_hours, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ext_id,
                    type_id,
                    clean_name,
                    version,
                    contract_version,
                    _json(raw_manifest),
                    manifest_toml_text,
                    _json(requested),
                    _json(approved),
                    trust_level,
                    _json(schema),
                    _json(values),
                    _json(actions),
                    _json(limits),
                    int(expected_interval_hours) if expected_interval_hours is not None else None,
                    now,
                    now,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE extensions SET type_id = ?, name = ?, version = ?, contract_version = ?,
                    manifest_json = ?, manifest_toml = ?, requested_scopes = ?, scopes = ?,
                    trust_level = ?, settings_schema = ?, settings_values = ?, actions_json = ?,
                    limits_json = ?, expected_interval_hours = ?, updated_at = ?,
                    last_seen_at = NULL, last_polled_at = NULL, paused_at = NULL, revoked_at = NULL
                WHERE id = ?
                """,
                (
                    type_id,
                    clean_name,
                    version,
                    contract_version,
                    _json(raw_manifest),
                    manifest_toml_text,
                    _json(requested),
                    _json(approved),
                    trust_level,
                    _json(schema),
                    _json(values),
                    _json(actions),
                    _json(limits),
                    int(expected_interval_hours) if expected_interval_hours is not None else None,
                    now,
                    ext_id,
                ),
            )
        cur = conn.execute(
            """
            INSERT INTO extension_tokens (
                extension_id, label, token_prefix, token_hash, created_at, expires_at,
                allowed_pan_ids
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ext_id,
                token_label,
                prefix,
                _hash(raw_token),
                now,
                expires_at.astimezone(UTC).isoformat() if expires_at is not None else None,
                pan_json,
            ),
        )
        token_id = int(cur.lastrowid)
        emit_event(
            conn,
            "extension.added",
            extension_id=ext_id,
            payload={"id": ext_id, "type_id": type_id, "name": clean_name, "scopes": approved},
        )
    return get_extension(conn, ext_id) or {}, token_id, raw_token


def update_manifest(
    conn: sqlite3.Connection,
    extension_id: str,
    manifest_toml: str,
    *,
    expected_manifest_sha256: str | None = None,
) -> dict[str, Any]:
    """Apply a manifest update to every instance of the same type, atomically.

    Scopes new to the manifest stay pending per instance; existing approvals, names, settings,
    trust level, PAN limits and paused/revoked state stay with each instance.
    """
    manifest = parse_manifest(manifest_toml)
    now = _now()
    with write_tx(conn):
        target = conn.execute(
            "SELECT * FROM extensions WHERE id = ?", (extension_id,)
        ).fetchone()
        if target is None:
            raise ValueError(f"Extension '{extension_id}' was not found.")
        type_id = str(target["type_id"] or target["id"])
        if manifest.id != type_id:
            raise ManifestError(
                f"This manifest is for '{manifest.id}', but this connection's type is '{type_id}'. "
                "Keep the same type id."
            )
        siblings = conn.execute(
            "SELECT * FROM extensions WHERE type_id = ? ORDER BY created_at, id",
            (type_id,),
        ).fetchall()
        if not siblings:
            siblings = [target]
        if expected_manifest_sha256 is not None:
            current_hashes = {
                manifest_canonical_hash(loads(row["manifest_json"], {}))
                for row in siblings
            }
            if current_hashes != {expected_manifest_sha256}:
                raise ManifestUpdateConflict(
                    "The manifest changed since the preview. Review the update preview again."
                )
        requested = list(manifest.scopes)
        planned: list[tuple[sqlite3.Row, list[str], dict[str, object], list[str]]] = []
        for row in siblings:
            old_settings = loads(row["settings_values"], {})
            if not isinstance(old_settings, dict):
                old_settings = {}
            compatible = {
                k: v
                for k, v in old_settings.items()
                if k in manifest.settings_schema.get("properties", {})
            }
            try:
                values = validate_settings_values(manifest.settings_schema, compatible)
            except ManifestError as exc:
                if row["revoked_at"] is not None:
                    # Revoked instances are not editable; keep the type update moving. Missing
                    # newly required settings are checked when the instance reconnects.
                    try:
                        values = validate_settings_values(
                            manifest.settings_schema,
                            compatible,
                            enforce_required=False,
                        )
                    except ManifestError:
                        values = validate_settings_values(
                            manifest.settings_schema, {}, enforce_required=False
                        )
                else:
                    raise ManifestError(
                        f"Instance '{row['name']}' ({row['id']}): settings are incompatible with "
                        f"this manifest ({exc}). Fix that instance's settings or keep the old setting keys."
                    ) from exc
            old_scopes = [str(s) for s in loads(row["scopes"], [])]
            requested_set = set(requested)
            kept_scopes = [s for s in old_scopes if s in requested_set]
            old_actions = {
                str(a.get("id"))
                for a in loads(row["actions_json"], [])
                if isinstance(a, dict) and a.get("id")
            }
            new_actions = {a.id for a in manifest.actions}
            removed = sorted(old_actions - new_actions)
            planned.append((row, kept_scopes, values, removed))
        archived: set[tuple[str, str]] = set()
        for row in siblings:
            old_json = str(row["manifest_json"] or "")
            if not old_json or old_json == "{}":
                continue
            old_manifest = loads(old_json, {})
            if not isinstance(old_manifest, dict) or not old_manifest:
                continue
            old_hash = manifest_canonical_hash(old_manifest)
            old_version = str(row["version"])
            key = (old_hash, old_version)
            if key in archived:
                continue
            archived.add(key)
            old_toml = row["manifest_toml"] if "manifest_toml" in row.keys() else None
            conn.execute(
                """
                INSERT INTO extension_manifest_history (
                    extension_id, type_id, version, contract_version, manifest_json,
                    manifest_toml, manifest_sha256, archived_at, replaced_by_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(row["id"]),
                    type_id,
                    old_version,
                    str(row["contract_version"]),
                    old_json,
                    old_toml,
                    old_hash,
                    now,
                    manifest.version,
                ),
            )
        for row, kept_scopes, values, removed in planned:
            row_id = str(row["id"])
            conn.execute(
                """
                UPDATE extensions SET version = ?, manifest_json = ?, manifest_toml = ?,
                    requested_scopes = ?, scopes = ?, settings_schema = ?, settings_values = ?,
                    actions_json = ?, limits_json = ?, updated_at = ? WHERE id = ?
                """,
                (
                    manifest.version,
                    _json(manifest.as_dict()),
                    manifest_toml,
                    _json(requested),
                    _json(kept_scopes),
                    _json(manifest.settings_schema),
                    _json(values),
                    _json([a.as_dict() for a in manifest.actions]),
                    _json(manifest.limits),
                    now,
                    row_id,
                ),
            )
            if removed:
                marks = ",".join("?" for _ in removed)
                inv_rows = conn.execute(
                    f"SELECT id FROM ext_action_invocations WHERE extension_id = ? "
                    f"AND status IN ('queued', 'claimed') AND action_id IN ({marks})",
                    (row_id, *removed),
                ).fetchall()
                inv_ids = [str(r["id"]) for r in inv_rows]
                if inv_ids:
                    conn.execute(
                        f"UPDATE ext_action_invocations SET status = 'failed', error = ?, "
                        f"updated_at = ?, completed_at = ? WHERE id IN ({','.join('?' for _ in inv_ids)})",
                        (
                            "This action was removed from the extension manifest.",
                            now,
                            now,
                            *inv_ids,
                        ),
                    )
                    conn.execute(
                        f"UPDATE ext_task_tokens SET revoked_at = ? WHERE invocation_id IN "
                        f"({','.join('?' for _ in inv_ids)}) AND revoked_at IS NULL",
                        (now, *inv_ids),
                    )
                    for inv_id in inv_ids:
                        emit_event(
                            conn,
                            "action.failed",
                            extension_id=row_id,
                            payload={"invocation_id": inv_id},
                        )
            emit_event(
                conn,
                "settings.changed",
                extension_id=row_id,
                payload={
                    "id": row_id,
                    "type_id": type_id,
                    "manifest_version": manifest.version,
                },
            )
        result = get_extension(conn, str(target["id"])) or {}
        result["updated_instance_ids"] = [str(r["id"]) for r, _, _, _ in planned]
        return result


def list_manifest_history(
    conn: sqlite3.Connection, extension_id: str
) -> dict[str, Any]:
    target = conn.execute(
        "SELECT id, type_id FROM extensions WHERE id = ?", (extension_id,)
    ).fetchone()
    if target is None:
        raise ValueError(f"Extension '{extension_id}' was not found.")
    type_id = str(target["type_id"] or target["id"])
    rows = conn.execute(
        "SELECT * FROM extension_manifest_history WHERE type_id = ? ORDER BY id DESC",
        (type_id,),
    ).fetchall()
    return {
        "extension_id": str(target["id"]),
        "type_id": type_id,
        "history": [
            {
                "id": int(row["id"]),
                "extension_id": row["extension_id"],
                "type_id": row["type_id"],
                "version": row["version"],
                "contract_version": row["contract_version"],
                "manifest_sha256": row["manifest_sha256"],
                "archived_at": row["archived_at"],
                "replaced_by_version": row["replaced_by_version"],
                "manifest_toml": row["manifest_toml"],
                "manifest": loads(row["manifest_json"], {}),
            }
            for row in rows
        ],
    }



def _require_extension(conn: sqlite3.Connection, extension_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM extensions WHERE id = ?", (extension_id,)).fetchone()
    if row is None:
        raise ValueError(f"Extension '{extension_id}' was not found.")
    return row


def _token_row(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "extension_id": row["extension_id"],
        "label": row["label"],
        "token_prefix": row["token_prefix"],
        "created_at": row["created_at"],
        "last_used_at": row["last_used_at"],
        "expires_at": row["expires_at"],
        "revoked_at": row["revoked_at"],
        "paused_at": row["paused_at"],
        "allowed_pan_ids": loads(row["allowed_pan_ids"], None),
    }


def get_extension(conn: sqlite3.Connection, extension_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM extensions WHERE id = ?", (extension_id,)).fetchone()
    if row is None:
        return None
    tokens = [
        _token_row(conn, r)
        for r in conn.execute(
            "SELECT * FROM extension_tokens WHERE extension_id = ? ORDER BY id DESC",
            (extension_id,),
        )
    ]
    requested = list(loads(row["requested_scopes"], []))
    scopes = list(loads(row["scopes"], []))
    settings_schema = loads(row["settings_schema"], {})
    settings_values = loads(row["settings_values"], {})
    from chavanni.core.extensions.manifest import validate_settings_values

    try:
        settings_values = validate_settings_values(settings_schema, dict(settings_values))
    except ManifestError:
        settings_values = dict(settings_values) if isinstance(settings_values, dict) else {}
    pending = [s for s in requested if s not in set(scopes)]
    now = datetime.now(UTC)
    last_polled = row["last_polled_at"]
    online = False
    if last_polled:
        try:
            online = (now - datetime.fromisoformat(str(last_polled))).total_seconds() <= 60
        except ValueError:
            online = False
    return {
        "id": row["id"],
        "type_id": str(row["type_id"] or row["id"]),
        "name": row["name"],
        "version": row["version"],
        "contract_version": row["contract_version"],
        "manifest": loads(row["manifest_json"], {}),
        "requested_scopes": requested,
        "scopes": scopes,
        "pending_scopes": pending,
        "trust_level": row["trust_level"],
        "settings_schema": settings_schema,
        "settings_values": settings_values,
        "actions": loads(row["actions_json"], []),
        "limits": {**DEFAULT_LIMITS, **loads(row["limits_json"], {})},
        "expected_interval_hours": row["expected_interval_hours"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_seen_at": row["last_seen_at"],
        "last_polled_at": row["last_polled_at"],
        "online": online,
        "paused_at": row["paused_at"],
        "revoked_at": row["revoked_at"],
        "tokens": tokens,
    }


def list_extensions(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT id FROM extensions ORDER BY created_at DESC, id").fetchall()
    return [ext for r in rows if (ext := get_extension(conn, str(r["id"]))) is not None]


def update_extension(
    conn: sqlite3.Connection,
    extension_id: str,
    *,
    name: str | None = None,
    approved_scopes: Sequence[str] | None = None,
    trust_level: str | None = None,
    settings_values: Mapping[str, object] | None = None,
    expected_interval_hours: int | None = None,
    clear_expected_interval: bool = False,
) -> dict[str, Any]:
    ext = _require_extension(conn, extension_id)
    if ext["revoked_at"] is not None:
        raise ValueError("This extension is revoked. Add it again to reconnect.")
    updates: dict[str, object] = {}
    if name is not None:
        clean = " ".join(str(name).split())[:200]
        if not clean:
            raise ValueError("Extension name cannot be empty.")
        updates["name"] = clean
    if trust_level is not None:
        if trust_level not in TRUST_LEVELS:
            raise ValueError("trust_level must be 'review', 'auto_clean' or 'never_auto'.")
        updates["trust_level"] = trust_level
    if approved_scopes is not None:
        requested = set(loads(ext["requested_scopes"], []))
        cleaned = normalize_scopes(approved_scopes)
        unknown = [s for s in cleaned if s not in requested]
        if unknown:
            raise ValueError(
                "Scope(s) not requested by this extension's manifest: " + ", ".join(unknown)
            )
        updates["scopes"] = _json(cleaned)
    schema = loads(ext["settings_schema"], {})
    if settings_values is not None:
        current = loads(ext["settings_values"], {})
        merged = validate_settings_values(schema, dict(settings_values), current=dict(current))
        updates["settings_values"] = _json(merged)
    if clear_expected_interval:
        updates["expected_interval_hours"] = None
    elif expected_interval_hours is not None:
        if not 1 <= int(expected_interval_hours) <= 24 * 365:
            raise ValueError("Expected interval must be between 1 and 8760 hours.")
        updates["expected_interval_hours"] = int(expected_interval_hours)
    if updates:
        updates["updated_at"] = _now()
        cols = ", ".join(f"{k} = ?" for k in updates)
        with write_tx(conn):
            conn.execute(
                f"UPDATE extensions SET {cols} WHERE id = ?",  # noqa: S608 - fixed column names
                (*updates.values(), extension_id),
            )
    emit_event(conn, "settings.changed", extension_id=extension_id, payload={"id": extension_id})
    return get_extension(conn, extension_id) or {}


def intersect_scopes(granted_scopes: Sequence[str], current_scopes: Sequence[str]) -> tuple[str, ...]:
    """Effective task scopes: the task grant narrowed by the extension's current approval."""
    current = {str(s) for s in current_scopes}
    granted: list[str] = []
    for raw in granted_scopes:
        scope = str(raw)
        if scope.endswith(":*"):
            if scope in current:
                granted.append(scope)
            else:
                prefix = scope[:-1]
                granted.extend(s for s in current if s.startswith(prefix) and not s.endswith(":*"))
        elif scope_granted(current, scope):
            granted.append(scope)
    return tuple(dict.fromkeys(granted))


def resolve_token(conn: sqlite3.Connection, raw_token: str) -> ExtensionIdentity | None:
    """Verify an extension or task Bearer token read-only; returns the caller's identity."""
    token = (raw_token or "").strip()
    if not token:
        return None
    now = _now()
    digest = _hash(token)
    prefix = token[:12]
    if token.startswith(TASK_TOKEN_PREFIX):
        rows = conn.execute(
            "SELECT * FROM ext_task_tokens WHERE token_prefix = ?", (prefix,)
        ).fetchall()
        row = None
        for cand in rows:
            if hmac.compare_digest(digest, str(cand["token_hash"])):
                row = cand
        if row is None or row["revoked_at"] is not None or str(row["expires_at"]) <= now:
            return None
        inv = conn.execute(
            "SELECT * FROM ext_action_invocations WHERE id = ?", (row["invocation_id"],)
        ).fetchone()
        if inv is None or inv["status"] != "claimed":
            return None
        if inv["claim_expires_at"] is not None and str(inv["claim_expires_at"]) <= now:
            return None
        ext = conn.execute(
            "SELECT * FROM extensions WHERE id = ?", (row["extension_id"],)
        ).fetchone()
        if ext is None or ext["revoked_at"] is not None or ext["paused_at"] is not None:
            return None
        token_row = conn.execute(
            "SELECT * FROM extension_tokens WHERE extension_id = ? AND revoked_at IS NULL "
            "AND paused_at IS NULL AND (expires_at IS NULL OR expires_at > ?) "
            "ORDER BY id DESC LIMIT 1",
            (row["extension_id"], now),
        ).fetchone()
        if token_row is None:
            # No live primary token remains: task-scoped calls stop too.
            return None
        if token_row["legacy_mcp_token_id"] is not None:
            mcp = conn.execute(
                "SELECT revoked_at, paused_at, expires_at FROM mcp_tokens WHERE id = ?",
                (int(token_row["legacy_mcp_token_id"]),),
            ).fetchone()
            if mcp is not None and (
                mcp["revoked_at"] is not None
                or mcp["paused_at"] is not None
                or (mcp["expires_at"] is not None and str(mcp["expires_at"]) <= now)
            ):
                return None
        ext_scopes = tuple(str(s) for s in loads(ext["scopes"], []))
        task_scopes = tuple(str(s) for s in loads(row["scopes"], []))
        scopes = intersect_scopes(task_scopes, ext_scopes)
        return ExtensionIdentity(
            token_id=None,
            extension_id=str(ext["id"]),
            version=str(ext["version"]),
            scopes=scopes,
            allowed_pan_ids=(
                tuple(loads(token_row["allowed_pan_ids"], []) or [])
                if token_row["allowed_pan_ids"] is not None
                else None
            ),
            trust_level=str(ext["trust_level"]),
            task_invocation_id=str(row["invocation_id"]),
        )
    rows = conn.execute(
        """
        SELECT t.*, e.version AS ext_version, e.scopes AS ext_scopes,
               e.trust_level, e.revoked_at AS ext_revoked_at, e.paused_at AS ext_paused_at,
               m.revoked_at AS mcp_revoked_at, m.expires_at AS mcp_expires_at,
               m.paused_at AS mcp_paused_at
        FROM extension_tokens t
        JOIN extensions e ON e.id = t.extension_id
        LEFT JOIN mcp_tokens m ON m.id = t.legacy_mcp_token_id
        WHERE t.token_prefix = ?
        """,
        (prefix,),
    ).fetchall()
    row = None
    for cand in rows:
        if hmac.compare_digest(digest, str(cand["token_hash"])):
            row = cand
    if row is None:
        return None
    if row["revoked_at"] is not None or row["ext_revoked_at"] is not None:
        return None
    if row["ext_paused_at"] is not None:
        return None
    if row["paused_at"] is not None or row["mcp_paused_at"] is not None:
        return None
    if row["expires_at"] is not None and str(row["expires_at"]) <= now:
        return None
    if row["mcp_revoked_at"] is not None:
        return None
    if row["mcp_expires_at"] is not None and str(row["mcp_expires_at"]) <= now:
        return None
    return ExtensionIdentity(
        token_id=int(row["id"]),
        extension_id=str(row["extension_id"]),
        version=str(row["ext_version"]),
        scopes=tuple(str(s) for s in loads(row["ext_scopes"], [])),
        allowed_pan_ids=(
            tuple(loads(row["allowed_pan_ids"], []) or [])
            if row["allowed_pan_ids"] is not None
            else None
        ),
        trust_level=str(row["trust_level"]),
    )


def _stale_timestamp(value: object, *, now_dt: datetime, seconds: float) -> bool:
    if value is None:
        return True
    try:
        then = datetime.fromisoformat(str(value))
        if then.tzinfo is None:
            then = then.replace(tzinfo=UTC)
        return (now_dt - then).total_seconds() >= seconds
    except ValueError:
        return True


def touch_token(
    conn: sqlite3.Connection, identity: ExtensionIdentity, *, version_header: str | None = None
) -> None:
    """Record last_used_at (throttled) and the extension's last_seen_at."""
    now_dt = datetime.now(UTC)
    now = now_dt.isoformat()
    ext_row = conn.execute(
        "SELECT last_seen_at FROM extensions WHERE id = ?", (identity.extension_id,)
    ).fetchone()
    need_seen = ext_row is not None and _stale_timestamp(
        ext_row["last_seen_at"], now_dt=now_dt, seconds=5
    )
    token_stale = False
    if identity.token_id is not None:
        row = conn.execute(
            "SELECT last_used_at FROM extension_tokens WHERE id = ?", (identity.token_id,)
        ).fetchone()
        token_stale = row is not None and _stale_timestamp(
            row["last_used_at"], now_dt=now_dt, seconds=60
        )
    _ = version_header
    if not (need_seen or token_stale):
        return
    with write_tx(conn):
        if need_seen or token_stale:
            conn.execute(
                "UPDATE extensions SET last_seen_at = ? WHERE id = ?",
                (now, identity.extension_id),
            )
        if token_stale and identity.token_id is not None:
            conn.execute(
                "UPDATE extension_tokens SET last_used_at = ? WHERE id = ?",
                (now, identity.token_id),
            )


def revoke_token(conn: sqlite3.Connection, token_id: int) -> bool:
    now = _now()
    row = conn.execute(
        "SELECT extension_id, legacy_mcp_token_id FROM extension_tokens WHERE id = ?",
        (token_id,),
    ).fetchone()
    if row is None:
        return False
    with write_tx(conn):
        cur = conn.execute(
            "UPDATE extension_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (now, token_id),
        )
        if cur.rowcount == 0:
            return False
        if row["legacy_mcp_token_id"] is not None:
            conn.execute(
                "UPDATE mcp_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (now, int(row["legacy_mcp_token_id"])),
            )
        if row["extension_id"]:
            active = conn.execute(
                "SELECT count(*) FROM extension_tokens WHERE extension_id = ? "
                "AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > ?)",
                (str(row["extension_id"]), now),
            ).fetchone()[0]
            if int(active) == 0:
                _cancel_extension_work(conn, str(row["extension_id"]), now)
    return True


def revoke_extension(conn: sqlite3.Connection, extension_id: str) -> bool:
    now = _now()
    with write_tx(conn):
        cur = conn.execute(
            "UPDATE extensions SET revoked_at = ?, updated_at = ? WHERE id = ? AND revoked_at IS NULL",
            (now, now, extension_id),
        )
        if cur.rowcount == 0:
            return False
        conn.execute(
            "UPDATE extension_tokens SET revoked_at = ? WHERE extension_id = ? AND revoked_at IS NULL",
            (now, extension_id),
        )
        conn.execute(
            "UPDATE mcp_tokens SET revoked_at = ? WHERE id IN ("
            "SELECT legacy_mcp_token_id FROM extension_tokens WHERE extension_id = ? "
            "AND legacy_mcp_token_id IS NOT NULL) AND revoked_at IS NULL",
            (now, extension_id),
        )
        _cancel_extension_work(conn, extension_id, now)
    return True


def _cancel_extension_work(conn: sqlite3.Connection, extension_id: str, now: str) -> None:
    """Cancel queued/claimed actions and refuse late task-token results for a revoked extension."""
    inv_ids = [
        str(r["id"])
        for r in conn.execute(
            "SELECT id FROM ext_action_invocations WHERE extension_id = ? AND status IN ('queued', 'claimed')",
            (extension_id,),
        )
    ]
    conn.execute(
        "UPDATE ext_action_invocations SET status = 'cancelled', updated_at = ?, completed_at = ? "
        "WHERE extension_id = ? AND status IN ('queued', 'claimed')",
        (now, now, extension_id),
    )
    conn.execute(
        "UPDATE ext_task_tokens SET revoked_at = ? WHERE extension_id = ? AND revoked_at IS NULL",
        (now, extension_id),
    )
    for inv_id in inv_ids:
        emit_event(
            conn,
            "action.cancelled",
            extension_id=extension_id,
            payload={"invocation_id": inv_id, "reason": "extension revoked"},
            conn_only=True,
        )


def pause_all_tokens(conn: sqlite3.Connection, now: str | None = None) -> int:
    """Pause every extension token after a restore until the owner confirms it."""
    stamp = now or _now()
    with write_tx(conn):
        cur = conn.execute(
            "UPDATE extension_tokens SET paused_at = ? WHERE revoked_at IS NULL AND paused_at IS NULL",
            (stamp,),
        )
        conn.execute("UPDATE mcp_tokens SET paused_at = ? WHERE revoked_at IS NULL AND paused_at IS NULL", (stamp,))
        conn.execute(
            "UPDATE extensions SET paused_at = ?, updated_at = ? WHERE revoked_at IS NULL AND paused_at IS NULL",
            (stamp, stamp),
        )
    return int(cur.rowcount)


def pause_tokens_on_db(db_path: Any, now: str | None = None) -> int:
    """Pause all extension tokens in a database file (after a restore or rollback to a backup)."""
    stamp = now or _now()
    con = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        has = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'extension_tokens'"
        ).fetchone()
        if has is None:
            return 0
        con.execute("BEGIN IMMEDIATE")
        try:
            cur = con.execute(
                "UPDATE extension_tokens SET paused_at = ? WHERE revoked_at IS NULL AND paused_at IS NULL",
                (stamp,),
            )
            con.execute(
                "UPDATE mcp_tokens SET paused_at = ? WHERE revoked_at IS NULL AND paused_at IS NULL",
                (stamp,),
            )
            con.execute(
                "UPDATE extensions SET paused_at = ?, updated_at = ? "
                "WHERE revoked_at IS NULL AND paused_at IS NULL",
                (stamp, stamp),
            )
        except BaseException:
            con.execute("ROLLBACK")
            raise
        else:
            con.execute("COMMIT")
            return int(cur.rowcount)
    finally:
        con.close()


def resume_extension(conn: sqlite3.Connection, extension_id: str) -> dict[str, Any]:
    now = _now()
    with write_tx(conn):
        conn.execute(
            "UPDATE extensions SET paused_at = NULL, updated_at = ? WHERE id = ?",
            (now, extension_id),
        )
        conn.execute(
            "UPDATE extension_tokens SET paused_at = NULL WHERE extension_id = ? AND revoked_at IS NULL",
            (extension_id,),
        )
        conn.execute(
            "UPDATE mcp_tokens SET paused_at = NULL WHERE id IN ("
            "SELECT legacy_mcp_token_id FROM extension_tokens WHERE extension_id = ? "
            "AND legacy_mcp_token_id IS NOT NULL)",
            (extension_id,),
        )
    return get_extension(conn, extension_id) or {}


def create_task_token(
    conn: sqlite3.Connection,
    *,
    extension_id: str,
    invocation_id: str,
    scopes: Sequence[str],
    ttl_seconds: int = 300,
) -> tuple[str, str]:
    raw = TASK_TOKEN_PREFIX + secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    with write_tx(conn):
        conn.execute(
            """
            INSERT INTO ext_task_tokens (
                token_hash, token_prefix, extension_id, invocation_id, scopes, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _hash(raw),
                raw[:12],
                extension_id,
                invocation_id,
                _json(normalize_scopes(list(scopes)) if scopes else []),
                now.isoformat(),
                (now + timedelta(seconds=ttl_seconds)).isoformat(),
            ),
        )
    return raw, raw[:12]


def emit_event(
    conn: sqlite3.Connection,
    event_type: str,
    *,
    extension_id: str | None,
    payload: Mapping[str, object] | None = None,
    conn_only: bool = False,
) -> None:
    """Record one durable event for the extension events cursor.

    Events are recorded inside the caller's transaction when there is one; `conn_only` marks an
    internal event that extensions do not need to see unless their scope matches.
    """
    _ = conn_only
    try:
        in_tx = conn.in_transaction
    except Exception:  # noqa: BLE001
        in_tx = False
    if in_tx:
        conn.execute(
            "INSERT INTO ext_events (type, extension_id, payload, created_at) VALUES (?, ?, ?, ?)",
            (event_type, extension_id, _json(dict(payload or {})), _now()),
        )
        return
    with write_tx(conn):
        conn.execute(
            "INSERT INTO ext_events (type, extension_id, payload, created_at) VALUES (?, ?, ?, ?)",
            (event_type, extension_id, _json(dict(payload or {})), _now()),
        )


__all__ = [
    "DEFAULT_LIMITS",
    "ExtensionIdentity",
    "TRUST_LEVELS",
    "clean_settings",
    "create_task_token",
    "emit_event",
    "get_extension",
    "list_extensions",
    "pause_all_tokens",
    "register_extension",
    "resume_extension",
    "revoke_extension",
    "revoke_token",
    "resolve_token",
    "touch_token",
    "update_extension",
    "update_manifest",
]


def clean_settings(values: object) -> dict[str, Any]:
    return dict(values) if isinstance(values, dict) else {}
