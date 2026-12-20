"""Parse and validate `chavanni-extension.toml` manifests (#204/#2)."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from typing import Any

from chavanni.core.extensions.scopes import CONTRACT_VERSION, manifest_scopes, normalize_scopes

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_VERSION_RE = re.compile(r"^[0-9A-Za-z+._-]{1,40}$")
_ACTION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SETTING_TYPES = frozenset({"string", "number", "integer", "boolean", "list", "enum", "text"})

DEFAULT_LIMITS = {
    "max_file_bytes": 10 * 1024 * 1024,
    "allowed_extensions": [".pdf", ".csv", ".xlsx", ".xls", ".json", ".txt", ".zip"],
    "submissions_per_day": 200,
    "max_pending": 50,
}


class ManifestError(ValueError):
    """A manifest that cannot be accepted; the message says how to fix it."""


@dataclass(frozen=True, slots=True)
class ActionSpec:
    id: str
    label: str
    when_offline: str = "disable"
    parameters: dict[str, Any] | None = None
    scopes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "when_offline": self.when_offline,
            "parameters": self.parameters or {},
            "scopes": list(self.scopes),
        }


@dataclass(frozen=True, slots=True)
class Manifest:
    id: str
    version: str
    contract: str
    scopes: tuple[str, ...]
    settings_schema: dict[str, Any]
    actions: tuple[ActionSpec, ...]
    limits: dict[str, Any]
    raw: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "contract": self.contract,
            "scopes": list(self.scopes),
            "settings": self.settings_schema,
            "actions": [a.as_dict() for a in self.actions],
            "limits": dict(self.limits),
            "raw": self.raw,
        }


def _validate_settings_entry(key: str, value: object) -> dict[str, Any]:
    if not key or not re.match(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$", key):
        raise ManifestError(f"Setting '{key}' needs a simple name (letters, digits, _ or -).")
    lowered = key.lower()
    if any(word in lowered for word in ("secret", "password", "token", "api_key", "apikey", "credential")):
        raise ManifestError(
            f"Setting '{key}' looks like a secret. Keep passwords, tokens and other secrets in "
            "the extension's own configuration, never in Chavanni settings."
        )
    if isinstance(value, str):
        value = {"type": "string"}
    if not isinstance(value, dict):
        raise ManifestError(f"Setting '{key}' must be a table describing its type.")
    spec = dict(value)
    kind = str(spec.get("type", "string")).strip().lower()
    if kind not in _SETTING_TYPES:
        raise ManifestError(
            f"Setting '{key}' has unsupported type '{kind}'. Use string, number, integer, "
            "boolean, list, enum or text."
        )
    if "secret" in spec or "password" in spec or str(spec.get("format", "")).lower() in (
        "password",
        "secret",
    ):
        raise ManifestError(
            f"Setting '{key}' cannot declare a secret field. Keep passwords, tokens and other "
            "secrets in the extension's own configuration, never in Chavanni settings."
        )
    spec["type"] = kind
    if kind == "enum" and not isinstance(spec.get("values", spec.get("enum")), list):
        raise ManifestError(f"Setting '{key}' of type enum needs a values list.")
    return spec


def normalize_settings_schema(section: object) -> dict[str, Any]:
    """Accept the flat manifest settings table (and a plain JSON Schema object's properties)."""
    if section is None:
        return {}
    if not isinstance(section, dict):
        raise ManifestError("The manifest's [settings] section must be a table.")
    # Allow a JSON-Schema style {"type":"object","properties":{...}} as well as the flat form.
    if section.get("type") == "object" and isinstance(section.get("properties"), dict):
        props = section["properties"]
        out = {}
        for key, spec in props.items():
            out[key] = _validate_settings_entry(str(key), spec)
        return {"type": "object", "properties": out, "required": list(section.get("required") or [])}
    props = {str(k): _validate_settings_entry(str(k), v) for k, v in section.items()}
    return {"type": "object", "properties": props}


def normalize_limits(section: object) -> dict[str, Any]:
    limits = dict(DEFAULT_LIMITS)
    if section is None:
        return limits
    if not isinstance(section, dict):
        raise ManifestError("The manifest's [limits] section must be a table.")
    if "max_file_bytes" in section:
        try:
            value = int(section["max_file_bytes"])
        except (TypeError, ValueError) as exc:
            raise ManifestError("limits.max_file_bytes must be a whole number of bytes.") from exc
        if not 1 <= value <= 50 * 1024 * 1024:
            raise ManifestError("limits.max_file_bytes must be between 1 byte and 50 MB.")
        limits["max_file_bytes"] = value
    if "allowed_extensions" in section:
        raw = section["allowed_extensions"]
        if not isinstance(raw, list) or not raw:
            raise ManifestError("limits.allowed_extensions must be a non-empty list.")
        exts = []
        for item in raw:
            text = str(item).strip().lower()
            if text and not text.startswith("."):
                text = "." + text
            if not re.match(r"^\.[a-z0-9]{1,10}$", text):
                raise ManifestError(f"limits.allowed_extensions has an invalid extension '{item}'.")
            exts.append(text)
        limits["allowed_extensions"] = sorted(set(exts))
    for key in ("submissions_per_day", "max_pending"):
        if key in section:
            try:
                value = int(section[key])
            except (TypeError, ValueError) as exc:
                raise ManifestError(f"limits.{key} must be a whole number.") from exc
            if not 1 <= value <= 100000:
                raise ManifestError(f"limits.{key} must be between 1 and 100000.")
            limits[key] = value
    return limits


def parse_manifest(text: str) -> Manifest:
    """Parse and validate a manifest TOML string."""
    try:
        raw = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, ValueError) as exc:
        raise ManifestError(f"Could not read the manifest as TOML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ManifestError("The manifest must be a TOML table.")
    ext_id = str(raw.get("id") or "").strip().lower()
    if not _ID_RE.match(ext_id):
        raise ManifestError(
            "The manifest needs an id of lowercase letters, digits, dots, dashes or underscores "
            "(for example 'corp-action-proposer')."
        )
    version = str(raw.get("version") or "").strip()
    if not version or not _VERSION_RE.match(version):
        raise ManifestError("The manifest needs a version such as '0.1.0'.")
    contract = str(raw.get("contract") or CONTRACT_VERSION).strip()
    if contract != CONTRACT_VERSION:
        raise ManifestError(
            f"The manifest asks for contract '{contract}', which this Chavanni does not support "
            f"(supported: {CONTRACT_VERSION})."
        )
    scopes = tuple(manifest_scopes(raw.get("scopes")))
    settings_schema = normalize_settings_schema(raw.get("settings"))
    limits = normalize_limits(raw.get("limits"))
    actions_raw = raw.get("actions") or []
    if not isinstance(actions_raw, list):
        raise ManifestError("[[actions]] must be a list of action tables.")
    actions: list[ActionSpec] = []
    seen_actions: set[str] = set()
    for item in actions_raw:
        if not isinstance(item, dict):
            raise ManifestError("Every [[actions]] entry must be a table.")
        aid = str(item.get("id") or "").strip().lower()
        if not _ACTION_ID_RE.match(aid):
            raise ManifestError("Every action needs an id of lowercase letters, digits, _ or -.")
        if aid in seen_actions:
            raise ManifestError(f"The action id '{aid}' is declared twice.")
        seen_actions.add(aid)
        label = str(item.get("label") or aid).strip()
        when_offline = str(item.get("when_offline") or "disable").strip().lower()
        if when_offline not in ("disable", "queue"):
            raise ManifestError(
                f"Action '{aid}' has when_offline='{when_offline}'. Use 'disable' or 'queue'."
            )
        params = item.get("parameters")
        if params is not None and not isinstance(params, dict):
            raise ManifestError(f"Action '{aid}' parameters must be a table.")
        raw_scopes = item.get("scopes") or []
        if isinstance(raw_scopes, str):
            raw_scopes = [raw_scopes]
        try:
            action_scopes = normalize_scopes(raw_scopes)
        except ValueError as exc:
            raise ManifestError(f"Action '{aid}' has an invalid scope: {exc}") from exc
        actions.append(
            ActionSpec(
                id=aid,
                label=label,
                when_offline=when_offline,
                parameters=params,
                scopes=tuple(action_scopes),
            )
        )
    return Manifest(
        id=ext_id,
        version=version,
        contract=contract,
        scopes=scopes,
        settings_schema=settings_schema,
        actions=tuple(actions),
        limits=limits,
        raw=raw,
    )


def validate_settings_values(
    schema: dict[str, Any], values: dict[str, Any], *, current: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Validate owner/extension supplied setting values against the manifest's schema."""
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict):
        return {}
    merged = dict(current or {})
    for key, value in values.items():
        if key not in props:
            raise ManifestError(f"Unknown setting '{key}' for this extension.")
        spec = props[key]
        kind = str(spec.get("type", "string"))
        if kind == "boolean":
            if not isinstance(value, bool):
                raise ManifestError(f"Setting '{key}' must be true or false.")
        elif kind == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ManifestError(f"Setting '{key}' must be a whole number.")
        elif kind == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ManifestError(f"Setting '{key}' must be a number.")
        elif kind == "list":
            if not isinstance(value, list) or any(isinstance(v, (dict, list)) for v in value):
                raise ManifestError(f"Setting '{key}' must be a list of simple values.")
        elif kind == "enum":
            allowed = spec.get("values", spec.get("enum", []))
            if value not in allowed:
                raise ManifestError(f"Setting '{key}' must be one of: {', '.join(map(str, allowed))}.")
        else:
            if not isinstance(value, str):
                raise ManifestError(f"Setting '{key}' must be text.")
        merged[key] = value
    for key, spec in props.items():
        if key not in merged and "default" in spec:
            merged[key] = spec["default"]
    return {k: merged[k] for k in props if k in merged}
