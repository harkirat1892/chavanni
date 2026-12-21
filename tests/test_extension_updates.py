"""Extension compatibility, connection capabilities, manifest preview and archive (#204)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from ca_world import World
from chavanni.core.extensions.features import SUPPORTED_EXTENSION_FEATURES
from chavanni.core.extensions.manifest import (
    ManifestError,
    manifest_canonical_hash,
    manifest_update_diff,
    parse_manifest,
)
from chavanni.core.extensions.scopes import SUPPORTED_CONTRACTS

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
