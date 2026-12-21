"""Extension compatibility, connection capabilities, manifest preview and archive (#204)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from chavanni.core.db.connect import write_tx
from chavanni.core.extensions.features import SUPPORTED_EXTENSION_FEATURES
from chavanni.core.extensions.manifest import (
    ManifestError,
    manifest_canonical_hash,
    manifest_update_diff,
    manifests_equal,
    parse_manifest,
)
from chavanni.core.extensions.scopes import SUPPORTED_CONTRACTS
from tests.support.corporate_action_world import World

ORIGIN = {"Origin": "https://localhost"}

MANIFEST_V1 = '''
id = "compat-ext"
version = "0.1.0"
contract = "chavanni/1"
requires = ["actions.long_poll"]

[scopes]
read = ["prices"]
submit = ["files"]

[settings]
sender = { type = "string", default = "owner@example.test" }
days = { type = "integer", default = 7 }

[limits]
max_pending = 20

[[actions]]
id = "check_now"
label = "Check now"
when_offline = "disable"

[[actions]]
id = "sync_later"
label = "Sync later"
when_offline = "queue"
'''

MANIFEST_V2 = '''
id = "compat-ext"
version = "0.2.0"
contract = "chavanni/1"
requires = ["actions.long_poll", "reports.cards"]

[scopes]
read = ["prices", "holdings"]
submit = ["files", "statements"]

[settings]
sender = { type = "string", default = "owner@example.test" }
mark_seen = { type = "boolean", default = false }

[limits]
max_pending = 30

[[actions]]
id = "check_now"
label = "Check mail now"
when_offline = "disable"
'''


def _register(client: TestClient, manifest: str = MANIFEST_V1, **extra: Any) -> dict[str, Any]:
    body = {
        "name": "Compat extension",
        "manifest_toml": manifest,
        "trust_level": "review",
        "expires_in_days": 90,
        **extra,
    }
    res = client.post("/api/settings/extensions", json=body, headers=ORIGIN)
    assert res.status_code == 200, res.text
    return res.json()


def _headers(reg: dict[str, Any]) -> dict[str, str]:
    ext = reg["extension"]
    return {
        "Authorization": f"Bearer {reg['token']}",
        "Chavanni-Contract": "chavanni/1",
        "Chavanni-Extension": f"{ext['id']}/{ext['version']}",
    }


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.conn.close()


def test_manifest_requires_canonical_hash_and_update_diff() -> None:
    manifest = parse_manifest(MANIFEST_V1)
    assert manifest.requires == ("actions.long_poll",)
    assert manifest.as_dict()["requires"] == ["actions.long_poll"]
    assert "actions.long_poll" in SUPPORTED_EXTENSION_FEATURES
    assert SUPPORTED_CONTRACTS == frozenset({"chavanni/1"})

    same_content_new_version = MANIFEST_V1.replace('version = "0.1.0"', 'version = "0.1.1"')
    assert manifest_canonical_hash(manifest) == manifest_canonical_hash(
        parse_manifest("# comment\n" + same_content_new_version)
    )
    v2 = parse_manifest(MANIFEST_V2)
    assert manifest_canonical_hash(manifest) != manifest_canonical_hash(v2)

    with pytest.raises(ManifestError, match="requires.*list"):
        parse_manifest('id = "x"\nversion = "0.1.0"\ncontract = "chavanni/1"\nrequires = "x"\n')
    with pytest.raises(ManifestError, match="does not support"):
        parse_manifest(
            'id = "x"\nversion = "0.1.0"\ncontract = "chavanni/1"\n'
            'requires = ["future.feature"]\n'
        )
    with pytest.raises(ManifestError, match="supported: chavanni/1"):
        parse_manifest('id = "x"\nversion = "0.1.0"\ncontract = "chavanni/9"\n')
    # Older manifests without requires remain valid.
    legacy = MANIFEST_V1.split('requires = ["actions.long_poll"]', 1)[0] + MANIFEST_V1.split(
        'requires = ["actions.long_poll"]', 1
    )[1]
    assert parse_manifest(legacy).requires == ()

    result = manifest_update_diff(manifest.as_dict(), v2)
    diff = result["diff"]
    assert result["changed"] is True
    assert diff["requires"] == {"added": ["reports.cards"], "removed": []}
    assert diff["scopes"] == {
        "added": ["read:holdings", "submit:statements"],
        "removed": [],
    }
    assert diff["settings"] == {
        "added": ["mark_seen"],
        "removed": ["days"],
        "type_changed": [],
        "changed": [],
        "required_added": [],
        "required_removed": [],
    }
    assert diff["actions"] == {
        "added": [],
        "removed": ["sync_later"],
        "changed": ["check_now"],
    }
    assert diff["limits"] == {"changed": ["max_pending"]}
    warnings = " ".join(result["warnings"]).lower()
    assert "removing scopes" not in warnings
    assert "removing actions" in warnings
    assert "removing settings" in warnings


def test_connection_endpoint_capabilities_scopes_and_no_secrets(world: World) -> None:
    client = world.client()
    reg = _register(
        client,
        scopes=["submit:files"],
        settings_values={"sender": "filters@example.test"},
    )
    headers = _headers(reg)
    res = client.get("/api/ext/connection", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["extension_id"] == reg["extension"]["id"]
    assert data["type_id"] == "compat-ext"
    assert data["version"] == "0.1.0"
    assert data["contract"] == "chavanni/1"
    assert data["contracts"] == ["chavanni/1"]
    assert "actions.long_poll" in data["features"]
    assert data["requires"] == ["actions.long_poll"]
    manifest = parse_manifest(MANIFEST_V1)
    assert data["manifest_sha256"] == manifest_canonical_hash(manifest)
    assert data["requested_scopes"] == ["read:prices", "submit:files"]
    assert data["approved_scopes"] == ["submit:files"]
    assert data["pending_scopes"] == ["read:prices"]
    assert [a["id"] for a in data["actions"]] == ["check_now", "sync_later"]
    assert set(data["settings_schema"]["properties"]) == {"sender", "days"}
    assert data["limits"]["max_pending"] == 20
    assert "settings_values" not in data and "values" not in data
    assert reg["token"] not in res.text
    assert "filters@example.test" not in res.text

    # Same token cannot claim another extension id.
    bad_headers = dict(headers, **{"Chavanni-Extension": "other-ext/0.1.0"})
    assert client.get("/api/ext/connection", headers=bad_headers).status_code == 403
    assert client.get("/api/ext/connection").status_code == 401
    missing_contract = {
        "Authorization": headers["Authorization"],
        "Chavanni-Extension": headers["Chavanni-Extension"],
    }
    assert client.get("/api/ext/connection", headers=missing_contract).status_code == 400

    # Revoking the extension invalidates the token for discovery as well.
    assert client.delete(f"/api/settings/extensions/{reg['extension']['id']}", headers=ORIGIN).status_code == 200
    assert client.get("/api/ext/connection", headers=headers).status_code == 401


def test_ext_connection_accepts_manifest_without_requires(world: World) -> None:
    client = world.client()
    no_requires = "\n".join(
        line for line in MANIFEST_V1.splitlines() if not line.startswith("requires =")
    )
    reg = _register(client, manifest=no_requires)
    data = client.get("/api/ext/connection", headers=_headers(reg)).json()
    assert data["requires"] == []
    assert data["contracts"] == ["chavanni/1"]


def test_manifest_preview_diff_update_and_archive(world: World) -> None:
    client = world.client()
    reg = _register(client)
    ext_id = reg["extension"]["id"]
    assert reg["extension"]["version"] == "0.1.0"
    assert reg["extension"]["manifest"]["requires"] == ["actions.long_poll"]

    preview = client.post(
        f"/api/settings/extensions/{ext_id}/manifest/preview",
        json={"manifest_toml": MANIFEST_V2},
        headers=ORIGIN,
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["id"] == "compat-ext" and data["version"] == "0.2.0"
    assert data["current_version"] == "0.1.0"
    assert data["requires"] == ["actions.long_poll", "reports.cards"]
    assert data["changed"] is True
    assert data["diff"]["scopes"]["added"] == ["read:holdings", "submit:statements"]
    assert data["diff"]["actions"]["removed"] == ["sync_later"]
    assert data["diff"]["settings"]["removed"] == ["days"]
    assert data["manifest_sha256"] == manifest_canonical_hash(parse_manifest(MANIFEST_V2))
    assert any("Removing actions" in warn for warn in data["warnings"])
    # Preview is read-only.
    current = client.get("/api/settings/extensions").json()["extensions"][0]
    assert current["version"] == "0.1.0"
    assert current["manifest"]["requires"] == ["actions.long_poll"]

    version_only = MANIFEST_V1.replace('version = "0.1.0"', 'version = "0.1.1"')
    noop = client.post(
        f"/api/settings/extensions/{ext_id}/manifest/preview",
        json={"manifest_toml": version_only},
        headers=ORIGIN,
    )
    assert noop.status_code == 200
    assert noop.json()["changed"] is False
    assert noop.json()["warnings"] == []

    bad_feature = MANIFEST_V2.replace('"reports.cards"', '"future.cards"')
    r = client.post(
        f"/api/settings/extensions/{ext_id}/manifest/preview",
        json={"manifest_toml": bad_feature},
        headers=ORIGIN,
    )
    assert r.status_code == 400 and "does not support" in r.json()["detail"]
    wrong_id = MANIFEST_V2.replace('id = "compat-ext"', 'id = "other-ext"')
    r = client.post(
        f"/api/settings/extensions/{ext_id}/manifest/preview",
        json={"manifest_toml": wrong_id},
        headers=ORIGIN,
    )
    assert r.status_code == 400 and "Keep the same type id" in r.json()["detail"]

    old_hash = manifest_canonical_hash(parse_manifest(MANIFEST_V1))
    updated = client.put(
        f"/api/settings/extensions/{ext_id}/manifest",
        json={"manifest_toml": MANIFEST_V2},
        headers=ORIGIN,
    )
    assert updated.status_code == 200, updated.text
    ext = updated.json()
    assert ext["version"] == "0.2.0"
    assert ext["manifest"]["requires"] == ["actions.long_poll", "reports.cards"]

    history = client.get(
        f"/api/settings/extensions/{ext_id}/manifest-history"
    ).json()
    assert history["type_id"] == "compat-ext"
    assert len(history["history"]) == 1
    entry = history["history"][0]
    assert entry["version"] == "0.1.0"
    assert entry["manifest_sha256"] == old_hash
    assert entry["manifest_toml"] == MANIFEST_V1
    assert entry["replaced_by_version"] == "0.2.0"
    assert [a["id"] for a in entry["manifest"]["actions"]] == ["check_now", "sync_later"]

    # Submit an update from a different instance of the same type; history stays type-wide.
    added = client.post(
        f"/api/settings/extensions/{ext_id}/instances",
        json={"name": "Second instance"},
        headers=ORIGIN,
    )
    assert added.status_code == 200, added.text
    v3 = MANIFEST_V2.replace('version = "0.2.0"', 'version = "0.3.0"').replace(
        'mark_seen = { type = "boolean", default = false }',
        'mark_seen = { type = "boolean", default = true }',
    )
    r = client.put(
        f"/api/settings/extensions/{added.json()['extension']['id']}/manifest",
        json={"manifest_toml": v3},
        headers=ORIGIN,
    )
    assert r.status_code == 200, r.text
    history = client.get(
        f"/api/settings/extensions/{ext_id}/manifest-history"
    ).json()["history"]
    assert [h["version"] for h in history] == ["0.2.0", "0.1.0"]
    assert history[0]["manifest_toml"] == MANIFEST_V2
    assert history[0]["manifest_sha256"] == manifest_canonical_hash(parse_manifest(MANIFEST_V2))
    assert client.get(
        "/api/settings/extensions/missing-ext/manifest-history"
    ).status_code == 404


def test_manifest_required_settings_change_is_reported() -> None:
    base = (
        'id = "req-ext"\nversion = "0.1.0"\ncontract = "chavanni/1"\n'
        'settings = { type = "object", properties = { x = { type = "string" } }, required = [] }\n'
    )
    required = base.replace('required = []', 'required = ["x"]')
    first = parse_manifest(base)
    second = parse_manifest(required)
    assert manifests_equal(first.as_dict(), second.as_dict()) is False
    diff = manifest_update_diff(first.as_dict(), second)
    assert diff["changed"] is True
    assert diff["diff"]["settings"]["required_added"] == ["x"]
    assert diff["diff"]["settings"]["required_removed"] == []
    assert any("required" in warning.lower() for warning in diff["warnings"])
    from chavanni.core.extensions.manifest import validate_settings_values

    with pytest.raises(ManifestError, match="required"):
        validate_settings_values(second.settings_schema, {})
    assert validate_settings_values(second.settings_schema, {"x": "ok"}) == {"x": "ok"}


def test_legacy_manifest_without_requires_can_reconnect_and_add_instance(world: World) -> None:
    client = world.client()
    no_requires = "\n".join(
        line for line in MANIFEST_V1.splitlines() if not line.startswith("requires =")
    )
    reg = _register(client, manifest=no_requires)
    ext_id = reg["extension"]["id"]

    def strip_requires_from_stored_manifest() -> None:
        row = world.conn.execute(
            "SELECT manifest_json FROM extensions WHERE id = ?", (ext_id,)
        ).fetchone()
        data = json.loads(row["manifest_json"])
        data.pop("requires", None)
        with write_tx(world.conn):
            world.conn.execute(
                "UPDATE extensions SET manifest_json = ?, manifest_toml = NULL WHERE id = ?",
                (json.dumps(data), ext_id),
            )

    strip_requires_from_stored_manifest()
    assert manifests_equal(
        parse_manifest(no_requires).as_dict(), json.loads(
            world.conn.execute(
                "SELECT manifest_json FROM extensions WHERE id = ?", (ext_id,)
            ).fetchone()["manifest_json"]
        )
    )
    explicit_empty = 'requires = []\n' + no_requires
    # Adding an instance with an explicit empty requires list is semantically unchanged.
    added = client.post(
        "/api/settings/extensions",
        json={
            "name": "Second instance",
            "manifest_toml": explicit_empty,
            "new_instance": True,
            "trust_level": "review",
        },
        headers=ORIGIN,
    )
    assert added.status_code == 200, added.text
    assert added.json()["extension"]["id"] != ext_id

    # Revoke and reconnect the original primary instance with the same manifest revision.
    assert client.delete(f"/api/settings/extensions/{ext_id}", headers=ORIGIN).status_code == 200
    reconnected = client.post(
        "/api/settings/extensions",
        json={
            "name": "Reconnected",
            "manifest_toml": explicit_empty,
            "reconnect_id": ext_id,
            "trust_level": "review",
        },
        headers=ORIGIN,
    )
    assert reconnected.status_code == 200, reconnected.text
    assert reconnected.json()["extension"]["id"] == ext_id
    assert reconnected.json()["extension"]["version"] == "0.1.0"


def test_manifest_update_rejects_stale_preview_hash_with_conflict(world: World) -> None:
    client = world.client()
    reg = _register(client)
    ext_id = reg["extension"]["id"]
    preview = client.post(
        f"/api/settings/extensions/{ext_id}/manifest/preview",
        json={"manifest_toml": MANIFEST_V2},
        headers=ORIGIN,
    ).json()
    assert preview["current_manifest_sha256"] == manifest_canonical_hash(
        parse_manifest(MANIFEST_V1)
    )
    assert preview["manifest_sha256"] == manifest_canonical_hash(parse_manifest(MANIFEST_V2))
    # Another update lands between preview and apply.
    concurrent = client.put(
        f"/api/settings/extensions/{ext_id}/manifest",
        json={"manifest_toml": MANIFEST_V2},
        headers=ORIGIN,
    )
    assert concurrent.status_code == 200
    stale = client.put(
        f"/api/settings/extensions/{ext_id}/manifest",
        json={
            "manifest_toml": MANIFEST_V2,
            "expected_manifest_sha256": preview["current_manifest_sha256"],
        },
        headers=ORIGIN,
    )
    assert stale.status_code == 409
    assert "changed since the preview" in stale.json()["detail"].lower()
    # A fresh preview uses the new current hash and applies cleanly.
    fresh = client.post(
        f"/api/settings/extensions/{ext_id}/manifest/preview",
        json={"manifest_toml": MANIFEST_V2},
        headers=ORIGIN,
    ).json()
    assert fresh["current_manifest_sha256"] == preview["manifest_sha256"]
    applied = client.put(
        f"/api/settings/extensions/{ext_id}/manifest",
        json={
            "manifest_toml": MANIFEST_V2,
            "expected_manifest_sha256": fresh["current_manifest_sha256"],
        },
        headers=ORIGIN,
    )
    assert applied.status_code == 200


def test_required_setting_update_skips_revoked_instance_until_reconnect(world: World) -> None:
    client = world.client()
    optional = (
        'id = "req-ext"\nversion = "0.1.0"\ncontract = "chavanni/1"\n'
        'settings = { type = "object", properties = { x = { type = "string" } }, required = [] }\n'
    )
    required = (
        'id = "req-ext"\nversion = "0.2.0"\ncontract = "chavanni/1"\n'
        'settings = { type = "object", properties = { x = { type = "string" } }, required = ["x"] }\n'
    )
    reg = _register(client, manifest=optional, settings_values={"x": "ok"})
    first_id = reg["extension"]["id"]
    added = client.post(
        f"/api/settings/extensions/{first_id}/instances",
        json={"name": "Will revoke"},
        headers=ORIGIN,
    )
    assert added.status_code == 200, added.text
    second_id = added.json()["extension"]["id"]
    assert client.delete(f"/api/settings/extensions/{second_id}", headers=ORIGIN).status_code == 200
    updated = client.put(
        f"/api/settings/extensions/{first_id}/manifest",
        json={"manifest_toml": required},
        headers=ORIGIN,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == "0.2.0"
    assert updated.json()["settings_values"] == {"x": "ok"}
    listed = client.get("/api/settings/extensions").json()["extensions"]
    revoked = next(e for e in listed if e["id"] == second_id)
    assert revoked["version"] == "0.2.0" and revoked["revoked_at"] is not None
    # Required-setting enforcement happens when the revoked instance reconnects.
    missing = client.post(
        "/api/settings/extensions",
        json={
            "name": "Will revoke",
            "manifest_toml": required,
            "reconnect_id": second_id,
            "trust_level": "review",
        },
        headers=ORIGIN,
    )
    assert missing.status_code == 400 and "required" in missing.json()["detail"].lower()
    reconnected = client.post(
        "/api/settings/extensions",
        json={
            "name": "Will revoke",
            "manifest_toml": required,
            "reconnect_id": second_id,
            "trust_level": "review",
            "settings_values": {"x": "filled"},
        },
        headers=ORIGIN,
    )
    assert reconnected.status_code == 200, reconnected.text
    assert reconnected.json()["extension"]["settings_values"] == {"x": "filled"}
