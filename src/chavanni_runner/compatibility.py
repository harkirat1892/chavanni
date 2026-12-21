"""Compatibility preflight for runner plugin updates/rollback against Chavanni."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from chavanni_runner.store import RunnerError, RunnerStore


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _instance_label(instance: dict[str, Any]) -> str:
    name = str(instance.get("name") or instance.get("id") or "extension")
    iid = str(instance.get("id") or "")
    return f"{name} ({iid})" if iid and iid != name else name


def preflight_update(
    store: RunnerStore,
    info: dict[str, Any],
    *,
    check_manifest: bool = True,
) -> dict[str, Any]:
    """Check target plugin contract/features/manifest against every connected instance.

    Missing contracts/features block. A different connection manifest or pending new scopes
    stages the update for owner action in Chavanni Connections. Unreachable/old Chavanni or
    non-200 responses warn and allow, recorded as unverified.
    """
    target = info["target"]
    current = info.get("current") or {}
    contract = str(target.get("contract") or "chavanni/1")
    target_hash = str(target.get("manifest_sha256") or "")
    target_scopes = set(target.get("scopes") or [])
    old_scopes = set(current.get("scopes") or [])
    added_scopes = target_scopes - old_scopes
    requires = [str(x) for x in (target.get("requires") or [])]
    instances = list(info.get("instances") or [])
    checked_at = _now_iso()
    warnings: list[str] = []
    errors: list[str] = []
    missing_features: set[str] = set()
    missing_contracts: set[str] = set()
    needs_manifest: list[dict[str, Any]] = []
    needs_scopes: list[dict[str, Any]] = []
    unverified: list[dict[str, Any]] = []
    checked = 0
    if not instances:
        return {
            "status": "not_applicable",
            "checked_at": checked_at,
            "target_version": str(target.get("version") or ""),
            "target_manifest_sha256": target_hash,
            "requires": requires,
            "contract": contract,
            "warnings": ["No extension instances are connected yet; compatibility will be checked by the SDK at startup."],
            "errors": [],
            "missing_features": [],
            "missing_contracts": [],
            "needs_manifest": [],
            "needs_scopes": [],
            "unverified_instances": [],
            "instances_checked": 0,
        }
    with httpx.Client(timeout=5.0, follow_redirects=False, trust_env=False) as client:
        for instance in instances:
            label = _instance_label(instance)
            url = str(instance.get("chavanni_url") or "").rstrip("/")
            extension_id = str(instance.get("extension_id") or "")
            if not url or not extension_id:
                unverified.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "reason": "Connection URL/extension ID is missing."})
                continue
            try:
                secrets = store.read_instance_env(str(instance.get("id") or ""))
            except RunnerError as exc:
                unverified.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "reason": f"Could not read instance token: {exc}"})
                continue
            token = str(secrets.get("CHAVANNI_TOKEN") or "")
            if not token:
                unverified.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "reason": "Instance has no Chavanni token."})
                continue
            headers = {
                "Authorization": f"Bearer {token}",
                "Chavanni-Contract": contract,
                "Chavanni-Extension": f"{extension_id}/{target.get('version') or '0.0.0'}",
            }
            try:
                response = client.get(f"{url}/api/ext/connection", headers=headers)
            except httpx.HTTPError as exc:
                unverified.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "reason": f"Chavanni could not be reached: {exc}"})
                continue
            checked += 1
            status = response.status_code
            if status == 404:
                # Older Chavanni: base chavanni/1 only, no feature discovery or manifest sync.
                if contract != "chavanni/1":
                    missing_contracts.add(contract)
                    errors.append(f"{label} at {url}: Chavanni is older and supports only contract chavanni/1, not {contract}.")
                if requires:
                    missing_features.update(requires)
                    errors.append(
                        f"{label} at {url}: update requires Chavanni feature(s) {', '.join(requires)}, "
                        "but this Chavanni is older and advertises no features. Update Chavanni or keep the current plugin version."
                    )
                else:
                    unverified.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "reason": "Older Chavanni: feature discovery and manifest sync are unavailable."})
                continue
            if status != 200:
                unverified.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "reason": f"Chavanni returned HTTP {status}; compatibility not verified."})
                continue
            try:
                body = response.json()
            except ValueError:
                unverified.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "reason": "Chavanni returned an unreadable compatibility response."})
                continue
            if not isinstance(body, dict):
                unverified.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "reason": "Chavanni returned an unexpected compatibility response."})
                continue
            contracts = body.get("contracts")
            supported_contracts = [str(x) for x in contracts] if isinstance(contracts, list) else ["chavanni/1"]
            if contract not in supported_contracts:
                missing_contracts.add(contract)
                errors.append(
                    f"{label} at {url}: plugin needs contract {contract}, but Chavanni supports "
                    f"{', '.join(supported_contracts)}. Update Chavanni."
                )
            features_raw = body.get("features")
            features = {str(x) for x in features_raw} if isinstance(features_raw, list) else set()
            missing = [item for item in requires if item not in features]
            if missing:
                missing_features.update(missing)
                errors.append(
                    f"{label} at {url}: update requires Chavanni feature(s) {', '.join(missing)}, "
                    "which this Chavanni does not advertise. Update Chavanni or keep the current plugin version."
                )
            if check_manifest and missing_contracts:
                continue
            current_hash = str(body.get("manifest_sha256") or "")
            if check_manifest and current_hash != target_hash:
                needs_manifest.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "current_manifest_sha256": current_hash})
                continue
            pending = {str(x) for x in (body.get("pending_scopes") or []) if isinstance(x, str)}
            waiting = sorted(added_scopes & pending)
            if check_manifest and waiting:
                needs_scopes.append({"id": instance.get("id"), "name": instance.get("name"), "url": url, "pending_scopes": waiting})
            elif not check_manifest and current_hash and current_hash != target_hash:
                warnings.append(
                    f"{label} at {url}: Chavanni's connection manifest differs from this snapshot; "
                    "update the manifest in Chavanni Connections if needed."
                )
    if errors:
        return {
            "status": "blocked",
            "checked_at": checked_at,
            "target_version": str(target.get("version") or ""),
            "target_manifest_sha256": target_hash,
            "requires": requires,
            "contract": contract,
            "warnings": warnings,
            "errors": errors,
            "missing_features": sorted(missing_features),
            "missing_contracts": sorted(missing_contracts),
            "needs_manifest": needs_manifest,
            "needs_scopes": needs_scopes,
            "unverified_instances": unverified,
            "instances_checked": checked,
        }
    if check_manifest and needs_manifest:
        return {
            "status": "needs_manifest",
            "checked_at": checked_at,
            "target_version": str(target.get("version") or ""),
            "target_manifest_sha256": target_hash,
            "requires": requires,
            "contract": contract,
            "warnings": warnings,
            "errors": [],
            "missing_features": [],
            "missing_contracts": [],
            "needs_manifest": needs_manifest,
            "needs_scopes": needs_scopes,
            "unverified_instances": unverified,
            "instances_checked": checked,
        }
    if check_manifest and needs_scopes:
        return {
            "status": "needs_scopes",
            "checked_at": checked_at,
            "target_version": str(target.get("version") or ""),
            "target_manifest_sha256": target_hash,
            "requires": requires,
            "contract": contract,
            "warnings": warnings,
            "errors": [],
            "missing_features": [],
            "missing_contracts": [],
            "needs_manifest": [],
            "needs_scopes": needs_scopes,
            "unverified_instances": unverified,
            "instances_checked": checked,
        }
    if unverified:
        for item in unverified:
            warnings.append(f"{item.get('name') or item.get('id')}: {item.get('reason')}")
        return {
            "status": "unverified",
            "checked_at": checked_at,
            "target_version": str(target.get("version") or ""),
            "target_manifest_sha256": target_hash,
            "requires": requires,
            "contract": contract,
            "warnings": warnings,
            "errors": [],
            "missing_features": [],
            "missing_contracts": [],
            "needs_manifest": [],
            "needs_scopes": [],
            "unverified_instances": unverified,
            "instances_checked": checked,
        }
    return {
        "status": "ok",
        "checked_at": checked_at,
        "target_version": str(target.get("version") or ""),
        "target_manifest_sha256": target_hash,
        "requires": requires,
        "contract": contract,
        "warnings": warnings,
        "errors": [],
        "missing_features": [],
        "missing_contracts": [],
        "needs_manifest": [],
        "needs_scopes": [],
        "unverified_instances": [],
        "instances_checked": checked,
    }
