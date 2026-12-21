"""Parse and validate `chavanni-extension.toml` manifests (#204/#2)."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from chavanni.core.extensions.features import SUPPORTED_EXTENSION_FEATURES
from chavanni.core.extensions.scopes import (
    CONTRACT_VERSION,
    SUPPORTED_CONTRACTS,
    manifest_scopes,
    normalize_scopes,
)

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_VERSION_RE = re.compile(r"^[0-9A-Za-z+._-]{1,40}$")
_ACTION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_FEATURE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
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
    requires: tuple[str, ...]
    raw: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "contract": self.contract,
            "requires": list(self.requires),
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


def parse_requires(raw: object) -> tuple[str, ...]:
    """Validate optional required feature tokens from a manifest's top-level `requires`."""
    if raw is None:
        return ()
    if isinstance(raw, str) or not isinstance(raw, list):
        raise ManifestError(
            "The manifest's `requires` field must be a list of feature names, for example "
            'requires = ["actions.long_poll"].'
        )
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not _FEATURE_RE.match(item.strip()):
            raise ManifestError(
                "Every entry in `requires` must be a feature name such as 'actions.long_poll'."
            )
        token = item.strip()
        if token not in SUPPORTED_EXTENSION_FEATURES:
            raise ManifestError(
                f"This extension requires Chavanni feature '{token}', which this Chavanni does "
                "not support. Update Chavanni or use an extension version that does not need it."
            )
        if token not in out:
            out.append(token)
    return tuple(out)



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
    if contract not in SUPPORTED_CONTRACTS:
        raise ManifestError(
            f"The manifest asks for contract '{contract}', which this Chavanni does not support "
            f"(supported: {', '.join(sorted(SUPPORTED_CONTRACTS))})."
        )
    requires = parse_requires(raw.get("requires"))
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
        requires=requires,
        raw=raw,
    )


def validate_settings_values(
    schema: dict[str, Any],
    values: dict[str, Any],
    *,
    current: dict[str, Any] | None = None,
    enforce_required: bool = True,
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
    if enforce_required:
        for key in schema.get("required") or []:
            if isinstance(key, str) and key not in merged:
                raise ManifestError(f"Setting '{key}' is required.")
    return {k: merged[k] for k in props if k in merged}


def manifest_requires(manifest: Mapping[str, Any] | None) -> list[str]:
    """Read `requires` from a stored manifest dict, including older manifests keeping it in raw."""
    if not isinstance(manifest, Mapping):
        return []
    value = manifest.get("requires")
    if value is None:
        raw = manifest.get("raw")
        if isinstance(raw, Mapping):
            value = raw.get("requires")
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str)]
    return []


def _manifest_raw(manifest: Manifest | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(manifest, Manifest):
        return manifest.raw
    if not isinstance(manifest, Mapping):
        return {}
    raw = manifest.get("raw")
    if isinstance(raw, Mapping):
        return raw
    return manifest


def manifest_canonical_hash(manifest: Manifest | Mapping[str, Any]) -> str:
    """SHA-256 of normalized manifest TOML content, ignoring formatting and version."""
    raw = _manifest_raw(manifest)
    comparable = {key: value for key, value in raw.items() if key != "version"}
    text = json.dumps(comparable, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _manifest_comparison_view(manifest: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(manifest)
    requires = manifest_requires(manifest)
    out["requires"] = requires
    raw = out.get("raw")
    if isinstance(raw, Mapping):
        raw_copy = dict(raw)
        raw_copy["requires"] = requires
        out["raw"] = raw_copy
    return out


def manifests_equal(left: object, right: object) -> bool:
    """Compare stored/parsed manifests while normalizing legacy missing `requires`."""
    if not isinstance(left, Mapping) or not isinstance(right, Mapping):
        return left == right
    return _canonical_json(_manifest_comparison_view(left)) == _canonical_json(
        _manifest_comparison_view(right)
    )


def _setting_properties(manifest: Mapping[str, Any]) -> Mapping[str, Any]:
    settings = manifest.get("settings")
    if isinstance(settings, Mapping) and isinstance(settings.get("properties"), Mapping):
        return settings["properties"]
    return {}


def _setting_type(spec: object) -> str:
    if isinstance(spec, Mapping):
        return str(spec.get("type") or "string").strip().lower()
    return "string"


def manifest_update_diff(
    current_manifest: Mapping[str, Any], new_manifest: Manifest
) -> dict[str, Any]:
    """Compare a stored manifest with a parsed replacement using stable field names."""
    old_scopes = {str(s) for s in (current_manifest.get("scopes") or []) if isinstance(s, str)}
    new_scopes = set(new_manifest.scopes)
    old_props = _setting_properties(current_manifest)
    new_props = new_manifest.settings_schema.get("properties", {})
    old_settings = current_manifest.get("settings")
    old_required_raw = (
        old_settings.get("required", [])
        if isinstance(old_settings, Mapping)
        else []
    )
    old_required = {
        str(x) for x in old_required_raw
    } if isinstance(old_required_raw, list) else set()
    new_required_raw = new_manifest.settings_schema.get("required", [])
    new_required = {
        str(x) for x in new_required_raw
    } if isinstance(new_required_raw, list) else set()
    old_keys = set(str(k) for k in old_props)
    new_keys = set(str(k) for k in new_props)
    common_settings = old_keys & new_keys
    type_changed = sorted(
        key for key in common_settings
        if _setting_type(old_props.get(key)) != _setting_type(new_props.get(key))
    )
    changed_settings = sorted(
        key for key in common_settings
        if key not in type_changed
        and _canonical_json(old_props.get(key)) != _canonical_json(new_props.get(key))
    )
    old_actions = {
        str(item.get("id")): item
        for item in (current_manifest.get("actions") or [])
        if isinstance(item, Mapping) and item.get("id")
    }
    new_actions = {item.id: item.as_dict() for item in new_manifest.actions}
    old_limits = current_manifest.get("limits")
    if not isinstance(old_limits, Mapping):
        old_limits = {}
    new_limits = new_manifest.limits
    limits_changed = sorted(
        key for key in set(old_limits) | set(new_limits)
        if _canonical_json(old_limits.get(key)) != _canonical_json(new_limits.get(key))
    )
    old_requires = set(manifest_requires(current_manifest))
    new_requires = set(new_manifest.requires)
    old_raw = _manifest_raw(current_manifest)
    new_raw = new_manifest.raw
    ignored_raw = {"id", "version", "contract", "requires", "scopes", "settings", "actions", "limits"}
    other_changed = sorted(
        key for key in (set(old_raw) | set(new_raw)) - ignored_raw
        if _canonical_json(old_raw.get(key)) != _canonical_json(new_raw.get(key))
    )
    old_contract = str(current_manifest.get("contract") or CONTRACT_VERSION)
    contract = {"from": old_contract, "to": new_manifest.contract} if old_contract != new_manifest.contract else None
    diff = {
        "contract": contract,
        "requires": {
            "added": sorted(new_requires - old_requires),
            "removed": sorted(old_requires - new_requires),
        },
        "scopes": {
            "added": sorted(new_scopes - old_scopes),
            "removed": sorted(old_scopes - new_scopes),
        },
        "settings": {
            "added": sorted(new_keys - old_keys),
            "removed": sorted(old_keys - new_keys),
            "type_changed": type_changed,
            "changed": changed_settings,
            "required_added": sorted(new_required - old_required),
            "required_removed": sorted(old_required - new_required),
        },
        "actions": {
            "added": sorted(set(new_actions) - set(old_actions)),
            "removed": sorted(set(old_actions) - set(new_actions)),
            "changed": sorted(
                key for key in set(old_actions) & set(new_actions)
                if _canonical_json(old_actions[key]) != _canonical_json(new_actions[key])
            ),
        },
        "limits": {"changed": limits_changed},
        "other_changed": other_changed,
    }
    warnings: list[str] = []
    if diff["scopes"]["removed"]:
        warnings.append(
            "Removing scopes revokes those approvals on every instance; adding them back later "
            "needs re-approval."
        )
    if diff["actions"]["removed"]:
        warnings.append(
            "Removing actions fails queued or claimed invocations and revokes their task tokens."
        )
    if diff["settings"]["removed"]:
        warnings.append(
            "Removing settings drops those saved values from every instance."
        )
    if diff["settings"]["type_changed"]:
        warnings.append(
            "Changing a setting's type can reject the update if an instance has an incompatible "
            "saved value; fix that instance's setting first."
        )
    if diff["settings"]["required_added"] or diff["settings"]["required_removed"]:
        warnings.append(
            "Changing which settings are required can affect validation for every instance; "
            "review existing values before applying."
        )
    return {
        "changed": bool(
            contract
            or any(diff["requires"].values())
            or any(diff["scopes"].values())
            or any(diff["settings"].values())
            or any(diff["actions"].values())
            or diff["limits"]["changed"]
            or other_changed
        ),
        "diff": diff,
        "warnings": warnings,
    }
