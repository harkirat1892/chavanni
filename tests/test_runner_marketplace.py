from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from chavanni_runner import config as runner_config
from chavanni_runner import marketplace as mkt
from chavanni_runner.store import RunnerError, RunnerStore

pytestmark = pytest.mark.runner_http


def _write_marketplace(root: Path, *, plugin_id="demo-ext", version="0.1.0", extra_meta=None, mode="service", command=None, extra_manifest=""):
    plugin = root / "extensions" / "demo"
    plugin.mkdir(parents=True, exist_ok=True)
    (root / "chavanni-marketplace.json").write_text(
        json.dumps(
            {
                "schema": "chavanni-marketplace/1",
                "id": "demo-market",
                "name": "Demo market",
                "plugins": [
                    {
                        "id": plugin_id,
                        "name": "Demo extension",
                        "version": version,
                        "description": "demo plugin",
                        "path": "extensions/demo",
                    }
                ],
            }
        )
    )
    (plugin / "chavanni-extension.toml").write_text(
        f'id = "{plugin_id}"\nversion = "{version}"\ncontract = "chavanni/1"\n{extra_manifest}'
    )
    meta = {
        "schema": "chavanni-runner-plugin/1",
        "mode": mode,
        "command": command or ["python3", "plugin.py", "--listen"],
        "env": ["DEMO_TOKEN"],
    }
    if extra_meta:
        meta.update(extra_meta)
    (plugin / "runner.json").write_text(json.dumps(meta))
    (plugin / "plugin.py").write_text("print('demo')\n")
    return plugin


def _store(tmp_path: Path) -> RunnerStore:
    return RunnerStore(tmp_path / "home")


def _use_official(monkeypatch: pytest.MonkeyPatch, source: Path | str, *, trusted: bool = True) -> None:
    monkeypatch.setenv(runner_config.ENV_OFFICIAL_MARKETPLACE_URL, str(source))
    monkeypatch.setenv(
        runner_config.ENV_TRUST_OFFICIAL_MARKETPLACE, "1" if trusted else "0"
    )


def _refresh_official(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, plugin_id="mail-fetcher", command=None):
    source = tmp_path / "official-market"
    _write_marketplace(source, plugin_id=plugin_id, command=command)
    _use_official(monkeypatch, source)
    return source


def test_store_is_private_and_official_plugins_install_and_uninstall(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    assert stat.S_IMODE(store.home.stat().st_mode) == 0o700
    source = _refresh_official(tmp_path, monkeypatch)
    markets = mkt.list_marketplaces(store)
    official = markets[0]
    assert official["name"] == runner_config.OFFICIAL_MARKETPLACE_NAME
    assert official["official"] is True and official["trusted"] is True
    assert official["status"] == "pending" and official["plugin_count"] == 0
    assert mkt.list_plugins(store) == []
    rec = mkt.refresh_official_marketplace(store)
    assert rec["status"] == "ready" and rec["name"] == runner_config.OFFICIAL_MARKETPLACE_NAME
    markets = mkt.list_marketplaces(store)
    assert markets[0]["status"] == "ready" and markets[0]["plugin_count"] == 1
    assert markets[0]["source"] == str(source.resolve())
    plugins = {p["id"]: p for p in mkt.list_plugins(store)}
    mail = plugins["mail-fetcher"]
    assert mail["official"] is True and mail["trusted"] is True
    assert mail["mode"] == "service" and not mail["installed"]
    installed = mkt.install_plugin(store, "mail-fetcher")
    assert installed["official"] is True and installed["trusted"] is True
    assert installed["command"] == ["python3", "plugin.py", "--listen"]
    snap = store.home / installed["path"]
    assert snap.is_dir() and stat.S_IMODE(snap.stat().st_mode) & 0o077 == 0
    assert 0o600 == stat.S_IMODE(store.state_path.stat().st_mode)
    assert [p["id"] for p in mkt.installed_plugins(store)] == ["mail-fetcher"]
    assert mkt.install_plugin(store, "mail-fetcher")["digest"] == installed["digest"]
    with store.transaction() as state:
        state["instances"].append({"id": "mail-1", "plugin_id": "mail-fetcher"})
    with pytest.raises(RunnerError, match="used by instance"):
        mkt.uninstall_plugin(store, "mail-fetcher")
    with store.transaction() as state:
        state["instances"] = []
    mkt.uninstall_plugin(store, "mail-fetcher")
    assert mkt.installed_plugins(store) == []


def test_official_trust_override_offline_failure_and_source_change(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    source = _refresh_official(tmp_path, monkeypatch)
    _use_official(monkeypatch, source, trusted=False)
    mkt.refresh_official_marketplace(store)
    plugin = {p["id"]: p for p in mkt.list_plugins(store)}["mail-fetcher"]
    assert plugin["official"] is True and plugin["trusted"] is False
    with pytest.raises(RunnerError, match="trust"):
        mkt.install_plugin(store, "mail-fetcher")
    rec = mkt.install_plugin(store, "mail-fetcher", trust_external=True)
    assert rec["official"] is True and rec["trusted"] is False
    old_snapshot = store.home / rec["path"]

    # Refresh failure on the same source preserves the last valid catalogue and snapshot.
    (source / "chavanni-marketplace.json").write_text("{bad")
    with pytest.raises(RunnerError, match="invalid|Could not"):
        mkt.refresh_official_marketplace(store)
    official = mkt.list_marketplaces(store)[0]
    assert official["status"] == "ready" and official["error"]
    assert {p["id"] for p in mkt.list_plugins(store)} == {"mail-fetcher"}
    assert old_snapshot.is_dir() and mkt.installed_plugins(store)[0]["id"] == "mail-fetcher"

    # Changing source never reuses the old cache, and a failed first fetch is non-fatal.
    missing = tmp_path / "missing-official"
    _use_official(monkeypatch, missing, trusted=True)
    official = mkt.list_marketplaces(store)[0]
    assert official["status"] == "pending" and official["plugin_count"] == 0
    assert mkt.list_plugins(store) == []
    assert old_snapshot.is_dir()
    with pytest.raises(RunnerError):
        mkt.refresh_official_marketplace(store)
    official = mkt.list_marketplaces(store)[0]
    assert official["status"] == "error" and official["error"]
    assert {p["id"] for p in mkt.list_plugins(store)} == set()
    assert old_snapshot.is_dir()


def test_legacy_bundled_records_migrate_without_elevating_custom_names(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    source = _refresh_official(tmp_path, monkeypatch)
    mkt.refresh_official_marketplace(store)
    rec = mkt.install_plugin(store, "mail-fetcher")
    state = store.load()
    state["official_marketplace"] = None
    rec_active = state["plugins"]["mail-fetcher"]["active"]
    rec_active.pop("official", None)
    rec_active.pop("trusted", None)
    rec_active["bundled"] = True
    rec_active["marketplace"] = "bundled"
    # A pre-existing custom marketplace using a reserved display name must not become trusted.
    import shutil

    custom_snapshot = store.home / "marketplaces" / "official" / "snapshot"
    shutil.copytree(source, custom_snapshot)
    state["marketplaces"] = [
        {"name": "official", "source": str(source), "kind": "path"}
    ]
    store.save(state)
    loaded = store.load()
    plugin_rec = loaded["plugins"]["mail-fetcher"]["active"]
    assert plugin_rec["marketplace"] == runner_config.OFFICIAL_MARKETPLACE_NAME
    assert plugin_rec["official"] is True and plugin_rec["trusted"] is True
    assert loaded["official_marketplace"] is None
    assert (store.home / rec["path"]).is_dir()
    # The custom 'official' record stays untrusted; ensuring the official marketplace adds its own.
    markets = {m["name"]: m for m in mkt.list_marketplaces(store)}
    assert markets["official"]["official"] is False and markets["official"]["trusted"] is False
    assert markets[runner_config.OFFICIAL_MARKETPLACE_NAME]["official"] is True
    with pytest.raises(RunnerError):
        mkt.add_marketplace(store, "bundled", str(source))


def test_custom_marketplace_add_install_update_remove_and_trust(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    source = tmp_path / "source-market"
    plugin_dir = _write_marketplace(source)
    with pytest.raises(RunnerError):
        mkt.add_marketplace(store, "bundled", str(source))
    rec = mkt.add_marketplace(store, "demo", str(source))
    assert rec["kind"] == "path"
    listing = {p["id"]: p for p in mkt.list_plugins(store) if p["id"] == "demo-ext"}
    assert listing["demo-ext"]["marketplace"] == "demo"
    assert listing["demo-ext"]["official"] is False and listing["demo-ext"]["trusted"] is False
    with pytest.raises(RunnerError, match="trust"):
        mkt.install_plugin(store, "demo-ext")
    installed = mkt.install_plugin(store, "demo-ext", trust_external=True)
    assert installed["version"] == "0.1.0" and installed["command"] == ["python3", "plugin.py", "--listen"]
    old_path = store.home / installed["path"]
    assert old_path.is_dir()
    (plugin_dir / "plugin.py").write_text("print('changed')\n")
    (plugin_dir / "chavanni-extension.toml").write_text(
        'id = "demo-ext"\nversion = "0.2.0"\ncontract = "chavanni/1"\n'
    )
    meta = json.loads((plugin_dir / "runner.json").read_text())
    (plugin_dir / "runner.json").write_text(json.dumps(meta))
    idx = json.loads((source / "chavanni-marketplace.json").read_text())
    idx["plugins"][0]["version"] = "0.2.0"
    (source / "chavanni-marketplace.json").write_text(json.dumps(idx))
    mkt.update_marketplace(store, "demo")
    listing = {p["id"]: p for p in mkt.list_plugins(store) if p["id"] == "demo-ext"}
    assert listing["demo-ext"]["version"] == "0.2.0"
    assert listing["demo-ext"]["installed_version"] == "0.1.0"
    assert listing["demo-ext"]["upgrade_available"] is True
    assert old_path.is_dir() and "changed" not in (old_path / "plugin.py").read_text()
    with pytest.raises(RunnerError, match="already installed"):
        mkt.install_plugin(store, "demo-ext", trust_external=True)
    upgraded = mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    assert upgraded["version"] == "0.2.0" and upgraded["digest"] != installed["digest"]
    assert "changed" in (store.home / upgraded["path"] / "plugin.py").read_text()
    with pytest.raises(RunnerError, match="Uninstall plugins"):
        mkt.remove_marketplace(store, "demo")
    mkt.uninstall_plugin(store, "demo-ext")
    mkt.remove_marketplace(store, "demo")
    assert [m["name"] for m in mkt.list_marketplaces(store)] == [
        runner_config.OFFICIAL_MARKETPLACE_NAME
    ]


def test_marketplace_validation_rejects_bad_metadata_paths_and_symlinks(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    source = tmp_path / "bad-market"
    _write_marketplace(source)
    link = tmp_path / "link-market"
    link.symlink_to(source)
    with pytest.raises(RunnerError, match="symbolic link"):
        mkt.add_marketplace(store, "sneaky", str(link))
    idx = json.loads((source / "chavanni-marketplace.json").read_text())
    idx["plugins"][0]["path"] = "../outside"
    (source / "chavanni-marketplace.json").write_text(json.dumps(idx))
    with pytest.raises(RunnerError, match="escapes|relative"):
        mkt.add_marketplace(store, "escape", str(source))
    _write_marketplace(source)
    plugin = source / "extensions" / "demo"
    (plugin / "link.py").symlink_to("/etc/hosts")
    with pytest.raises(RunnerError, match="symbolic link"):
        mkt.add_marketplace(store, "linkinside", str(source))
    _write_marketplace(source)
    (plugin / "link.py").unlink()
    (plugin / "runner.json").write_text("[]")
    with pytest.raises(RunnerError, match="object|schema"):
        mkt.add_marketplace(store, "arrayrunner", str(source))
    _write_marketplace(source, extra_meta={"env": ["PATH"]})
    with pytest.raises(RunnerError, match="environment variable"):
        mkt.add_marketplace(store, "badenv", str(source))
    _write_marketplace(source, extra_meta={"schema": "other"})
    with pytest.raises(RunnerError, match="schema"):
        mkt.add_marketplace(store, "badschema", str(source))
    _write_marketplace(source, extra_meta={"mode": "tool"})
    with pytest.raises(RunnerError, match="usage"):
        mkt.add_marketplace(store, "nousage", str(source))
    # Duplicate plugin id against the fetched official marketplace is rejected.
    official = tmp_path / "official"
    _write_marketplace(official, plugin_id="mail-fetcher")
    _use_official(monkeypatch, official)
    mkt.refresh_official_marketplace(store)
    _write_marketplace(source, plugin_id="mail-fetcher")
    with pytest.raises(RunnerError, match="already provided|provided by"):
        mkt.add_marketplace(store, "dupe", str(source))
    (source / "chavanni-marketplace.json").write_text("{bad")
    with pytest.raises(RunnerError, match="invalid"):
        mkt.add_marketplace(store, "badjson", str(source))


def test_failed_state_save_never_loses_installed_snapshot_or_rolls_back_update(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    _refresh_official(tmp_path, monkeypatch)
    mkt.refresh_official_marketplace(store)
    original_save = store._save_locked

    def fail_save(state):
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save_locked", fail_save)
    with pytest.raises(OSError):
        mkt.install_plugin(store, "mail-fetcher")
    monkeypatch.setattr(store, "_save_locked", original_save)
    assert mkt.installed_plugins(store) == []
    rec = mkt.install_plugin(store, "mail-fetcher")
    snap = store.home / rec["path"]
    assert snap.is_dir()
    monkeypatch.setattr(store, "_save_locked", fail_save)
    with pytest.raises(OSError):
        mkt.uninstall_plugin(store, "mail-fetcher")
    monkeypatch.setattr(store, "_save_locked", original_save)
    assert snap.is_dir() and mkt.installed_plugins(store)[0]["id"] == "mail-fetcher"
    source = tmp_path / "upd"
    plugin = _write_marketplace(source)
    mkt.add_marketplace(store, "upd", str(source))
    old_installed = mkt.install_plugin(store, "demo-ext", trust_external=True)
    old_snap = store.home / old_installed["path"]
    (plugin / "chavanni-extension.toml").write_text(
        'id = "demo-ext"\nversion = "0.2.0"\ncontract = "chavanni/1"\n'
    )
    idx = json.loads((source / "chavanni-marketplace.json").read_text())
    idx["plugins"][0]["version"] = "0.2.0"
    (source / "chavanni-marketplace.json").write_text(json.dumps(idx))
    mkt.update_marketplace(store, "upd")
    monkeypatch.setattr(store, "_save_locked", fail_save)
    with pytest.raises(OSError):
        mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    monkeypatch.setattr(store, "_save_locked", original_save)
    assert old_snap.is_dir()
    assert mkt.installed_plugins(store)[-1]["version"] == "0.1.0"
    (plugin / "chavanni-extension.toml").write_text(
        'id = "demo-ext"\nversion = "0.3.0"\ncontract = "chavanni/1"\n'
    )
    idx["plugins"][0]["version"] = "0.3.0"
    (source / "chavanni-marketplace.json").write_text(json.dumps(idx))
    monkeypatch.setattr(store, "_save_locked", fail_save)
    with pytest.raises(OSError):
        mkt.update_marketplace(store, "upd")
    monkeypatch.setattr(store, "_save_locked", original_save)
    listing = {p["id"]: p for p in mkt.list_plugins(store)}
    assert listing["demo-ext"]["version"] == "0.2.0"


def test_installed_ids_are_reserved_and_relative_source_is_persisted_absolute(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    source_a = tmp_path / "market-a"
    _write_marketplace(source_a, plugin_id="held-ext")
    monkeypatch.chdir(tmp_path)
    rec = mkt.add_marketplace(store, "market-a", "market-a")
    assert rec["source"] == str(source_a.resolve())
    mkt.install_plugin(store, "held-ext", trust_external=True)
    other = source_a / "extensions" / "other"
    other.mkdir(parents=True)
    (other / "chavanni-extension.toml").write_text(
        'id = "other-ext"\nversion = "0.1.0"\ncontract = "chavanni/1"\n'
    )
    (other / "runner.json").write_text(
        json.dumps(
            {
                "schema": "chavanni-runner-plugin/1",
                "mode": "tool",
                "command": ["chavanni-convert"],
                "env": [],
                "usage": "x",
            }
        )
    )
    idx = json.loads((source_a / "chavanni-marketplace.json").read_text())
    idx["plugins"] = [
        {
            "id": "other-ext",
            "name": "Other",
            "version": "0.1.0",
            "description": "",
            "path": "extensions/other",
        }
    ]
    (source_a / "chavanni-marketplace.json").write_text(json.dumps(idx))
    mkt.update_marketplace(store, "market-a")
    source_b = tmp_path / "market-b"
    _write_marketplace(source_b, plugin_id="held-ext")
    with pytest.raises(RunnerError, match="installed from"):
        mkt.add_marketplace(store, "market-b", str(source_b))


def test_malformed_metadata_errors_are_runner_errors_and_store_states_are_validated(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    source = tmp_path / "bad"
    plugin = _write_marketplace(source)
    (plugin / "chavanni-extension.toml").write_bytes(b"\xff\xfeid = 1")
    with pytest.raises(RunnerError):
        mkt.add_marketplace(store, "utf8", str(source))
    _write_marketplace(source)
    idx = json.loads((source / "chavanni-marketplace.json").read_text())
    idx["plugins"][0]["path"] = "extensions/\x00demo"
    (source / "chavanni-marketplace.json").write_text(json.dumps(idx))
    with pytest.raises(RunnerError):
        mkt.add_marketplace(store, "nul", str(source))
    _write_marketplace(source, extra_meta={"env": ["LD_AUDIT"]})
    with pytest.raises(RunnerError, match="environment variable"):
        mkt.add_marketplace(store, "ldaudit", str(source))
    _write_marketplace(source)
    (source / "chavanni-marketplace.json").write_text(
        json.dumps(
            {
                "schema": "chavanni-marketplace/1",
                "id": "x",
                "name": "X",
                "plugins": [
                    {
                        "id": "demo-ext",
                        "name": "Demo",
                        "version": "0.1.0",
                        "description": "",
                        "path": "extensions/demo",
                    }
                ],
            }
        )
    )

    def no_git(*args, **kwargs):
        raise FileNotFoundError("git not found")

    monkeypatch.setattr(mkt.subprocess, "Popen", no_git)
    with pytest.raises(RunnerError, match="Could not fetch marketplace"):
        mkt.add_marketplace(store, "gitfail", "https://example.test/market.git")
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    (tree / "sub" / "linkdir").symlink_to("/etc")
    with pytest.raises(RunnerError, match="Symbolic link"):
        mkt._validate_tree_no_links(tree)
    store.state_path.write_text(json.dumps({"schema": "chavanni-runner-state/1", "plugins": ["bad"]}))
    with pytest.raises(RunnerError, match="list of objects"):
        store.load()
    store.state_path.write_text(
        json.dumps(
            {
                "schema": "chavanni-runner-state/1",
                "official_marketplace": {"source": "x", "kind": "git", "status": "weird", "trusted": True},
            }
        )
    )
    with pytest.raises(RunnerError, match="status"):
        store.load()


def test_official_refresh_twice_and_conflict_records_error(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    _refresh_official(tmp_path, monkeypatch)
    mkt.refresh_official_marketplace(store)
    # Refreshing the already-ready official marketplace must not conflict with itself.
    mkt.refresh_official_marketplace(store)
    assert mkt.list_marketplaces(store)[0]["status"] == "ready"
    # A custom marketplace/installed plugin conflict is recorded as a sanitized refresh error.
    other = tmp_path / "custom-same-id"
    _write_marketplace(other, plugin_id="other-ext")
    mkt.add_marketplace(store, "custom", str(other))
    # Change official source to provide a plugin id already installed from custom.
    mkt.install_plugin(store, "other-ext", trust_external=True)
    conflict = tmp_path / "official-conflict"
    _write_marketplace(conflict, plugin_id="other-ext")
    _use_official(monkeypatch, conflict)
    mkt.ensure_official_marketplace(store)
    with pytest.raises(RunnerError, match="installed from|cannot be claimed|provided"):
        mkt.refresh_official_marketplace(store)
    official = mkt.list_marketplaces(store)[0]
    assert official["status"] == "error" and official["error"]


def test_legacy_custom_marketplaces_using_reserved_names_are_isolated(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    _refresh_official(tmp_path, monkeypatch)
    # Simulate pre-migration custom marketplaces with both reserved names and installed plugins.
    for old_name, plugin_id in (
        (runner_config.OFFICIAL_MARKETPLACE_NAME, "custom-a"),
        (runner_config.OFFICIAL_CACHE_NAME, "custom-b"),
    ):
        source = tmp_path / f"src-{plugin_id}"
        _write_marketplace(source, plugin_id=plugin_id)
        # Create legacy state directly with snapshot in the old custom cache layout.
        import shutil

        shutil.copytree(source, store.home / "marketplaces" / old_name / "snapshot")
        state = store.load()
        state.setdefault("marketplaces", []).append(
            {"name": old_name, "source": str(source), "kind": "path"}
        )
        state.setdefault("plugins", {})[plugin_id] = {
            "active": {
                "id": plugin_id,
                "name": plugin_id,
                "version": "0.1.0",
                "description": "legacy",
                "marketplace": old_name,
                "digest": "0" * 64,
                "path": f"plugins/{plugin_id}/0.1.0-{ '0' * 12}",
                "mode": "service",
                "command": ["definitely-missing-legacy"],
                "env": [],
                "manifest_path": "chavanni-extension.toml",
            },
            "history": [],
        }
        # Make the fake installed snapshot path valid only for record validation if needed.
        store.save(state)
    # Also include a genuine legacy bundled official plugin alongside the conflicting custom names.
    state = store.load()
    state["plugins"]["mail-fetcher"] = {
        "active": {
            "id": "mail-fetcher",
            "name": "Mail",
            "version": "0.1.0",
            "description": "legacy official",
            "marketplace": "bundled",
            "bundled": True,
            "digest": "1" * 64,
            "path": f"plugins/mail-fetcher/0.1.0-{ '1' * 12}",
            "mode": "service",
            "command": ["chavanni-mail", "--listen"],
            "env": [],
            "manifest_path": "chavanni-extension.toml",
        },
        "history": [],
    }
    store.save(state)
    # Migrate via ensure/list; official refresh uses an isolated cache outside custom namespace.
    mkt.refresh_official_marketplace(store)
    markets = {m["name"]: m for m in mkt.list_marketplaces(store)}
    assert runner_config.OFFICIAL_MARKETPLACE_NAME in markets
    assert runner_config.OFFICIAL_CACHE_NAME not in markets
    renamed = [name for name in markets if name.startswith("custom-")]
    assert len(renamed) == 2
    assert all(markets[name]["official"] is False and markets[name]["trusted"] is False for name in renamed)
    official = markets[runner_config.OFFICIAL_MARKETPLACE_NAME]
    assert official["official"] is True and official["status"] == "ready"
    # Refreshing a migrated custom marketplace does not touch the official cache.
    for name in renamed:
        mkt.update_marketplace(store, name)
    assert mkt.list_marketplaces(store)[0]["status"] == "ready"
    # Installed plugin references moved to the renamed custom marketplaces.
    state = store.load()
    by_id = {pid: bundle["active"] for pid, bundle in state["plugins"].items()}
    assert by_id["custom-a"]["marketplace"] in renamed
    assert by_id["custom-b"]["marketplace"] in renamed
    assert by_id["custom-a"]["marketplace"] != by_id["custom-b"]["marketplace"]
    assert by_id["mail-fetcher"]["marketplace"] == runner_config.OFFICIAL_MARKETPLACE_NAME
    assert by_id["mail-fetcher"]["official"] is True and by_id["mail-fetcher"]["trusted"] is True


def test_invalid_official_source_override_is_nonfatal_and_surfaced(tmp_path: Path, monkeypatch):
    monkeypatch.setenv(runner_config.ENV_TRUST_OFFICIAL_MARKETPLACE, "0")
    _write_marketplace(tmp_path / "custom")
    for index, bad in enumerate(
        (
            "~nonexistent_chavanni_user/marketplace",
            str(tmp_path / ("a" * 300)),
        )
    ):
        store = _store(tmp_path / f"home-{index}")
        monkeypatch.setenv(runner_config.ENV_OFFICIAL_MARKETPLACE_URL, bad)
        mkt.add_marketplace(store, "custom", str(tmp_path / "custom"))
        official = mkt.list_marketplaces(store)[0]
        assert official["name"] == runner_config.OFFICIAL_MARKETPLACE_NAME
        assert official["status"] == "pending" and official["plugin_count"] == 0
        assert {p["id"] for p in mkt.list_plugins(store)} == {"demo-ext"}
        with pytest.raises(RunnerError):
            mkt.refresh_official_marketplace(store)
        official = mkt.list_marketplaces(store)[0]
        assert official["status"] == "error" and official["error"]
        # Local custom state still works.
        mkt.install_plugin(store, "demo-ext", trust_external=True)


def test_conflicting_custom_name_migration_rolls_back_if_state_save_fails(tmp_path: Path, monkeypatch):
    import shutil

    store = _store(tmp_path)
    source = tmp_path / "old-custom"
    _write_marketplace(source)
    shutil.copytree(source, store.home / "marketplaces" / runner_config.OFFICIAL_MARKETPLACE_NAME / "snapshot")
    state = store.load()
    state["marketplaces"].append(
        {"name": runner_config.OFFICIAL_MARKETPLACE_NAME, "source": str(source), "kind": "path"}
    )
    store.save(state)
    original_save = store._save_locked

    def fail_save(state):
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save_locked", fail_save)
    with pytest.raises(OSError):
        mkt.ensure_official_marketplace(store)
    monkeypatch.setattr(store, "_save_locked", original_save)
    old_root = store.home / "marketplaces" / runner_config.OFFICIAL_MARKETPLACE_NAME
    renamed_root = store.home / "marketplaces" / f"custom-{runner_config.OFFICIAL_MARKETPLACE_NAME}"
    assert old_root.is_dir() and not renamed_root.exists()
    loaded = store.load()
    assert [m["name"] for m in loaded["marketplaces"]] == [runner_config.OFFICIAL_MARKETPLACE_NAME]
    mkt.ensure_official_marketplace(store)
    loaded = store.load()
    assert loaded["marketplaces"][0]["name"] != runner_config.OFFICIAL_MARKETPLACE_NAME
    assert not old_root.exists() and renamed_root.is_dir()
