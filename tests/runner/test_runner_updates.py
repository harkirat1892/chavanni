from __future__ import annotations

import json
from pathlib import Path

import pytest

from chavanni_runner import marketplace as mkt
from chavanni_runner import store as store_module
from chavanni_runner.store import RunnerError, RunnerStore

pytestmark = pytest.mark.runner_http


def _write_plugin(
    root: Path,
    *,
    version: str,
    manifest_extra: str = "",
    actions: str = "",
    command: list[str] | None = None,
    env: list[str] | None = None,
    mode: str = "service",
    plugin_id: str = "demo-ext",
    runner_extra: dict | None = None,
):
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
        f'id = "{plugin_id}"\nversion = "{version}"\ncontract = "chavanni/1"\n'
        f"{manifest_extra}\n{actions}\n"
    )
    meta = {
        "schema": "chavanni-runner-plugin/1",
        "mode": mode,
        "command": command or ["python3", "plugin.py"],
        "env": list(env or []),
    }
    if mode == "tool":
        meta["usage"] = "plugin.py"
    if runner_extra:
        meta.update(runner_extra)
    (plugin / "runner.json").write_text(json.dumps(meta))
    (plugin / "plugin.py").write_text("print('demo')\n")
    return plugin


def _store(tmp_path: Path) -> RunnerStore:
    return RunnerStore(tmp_path / "home")


def test_legacy_state_migrates_to_bundled_history_and_saves_new_schema(tmp_path: Path):
    store = _store(tmp_path)
    rec = {
        "id": "demo-ext",
        "name": "Demo",
        "version": "0.1.0",
        "description": "legacy",
        "marketplace": "demo",
        "digest": "a" * 64,
        "path": f"plugins/demo-ext/0.1.0-{'a' * 12}",
        "mode": "tool",
        "command": ["python3", "run.py"],
        "env": [],
        "usage": "run",
        "manifest_path": "chavanni-extension.toml",
    }
    store.state_path.write_text(
        json.dumps(
            {
                "schema": store_module.LEGACY_STATE_SCHEMA,
                "marketplaces": [],
                "plugins": [rec],
                "instances": [],
            }
        )
    )
    loaded = store.load()
    assert set(loaded["plugins"]) == {"demo-ext"}
    bundle = loaded["plugins"]["demo-ext"]
    assert bundle["active"]["version"] == "0.1.0"
    assert bundle["history"] == []
    store.save(loaded)
    raw = json.loads(store.state_path.read_text())
    assert raw["schema"] == store_module.STATE_SCHEMA
    assert isinstance(raw["plugins"], dict)
    # A mismatched bundle key or history record is rejected rather than silently accepted.
    raw["plugins"]["other-ext"] = {"active": rec, "history": []}
    store.state_path.write_text(json.dumps(raw))
    with pytest.raises(RunnerError, match="does not match"):
        store.load()


def test_update_preview_diff_history_retention_rollback_and_uninstall(tmp_path: Path):
    store = _store(tmp_path)
    source = tmp_path / "market"
    _write_plugin(
        source,
        version="0.1.0",
        manifest_extra=(
            '[scopes]\nsubmit = ["files"]\nread = ["prices"]\n\n'
            '[settings]\nfolder = { type = "string", default = "INBOX" }\n'
            'port = { type = "integer", default = 993 }\n'
        ),
        actions='[[actions]]\nid = "check_now"\nlabel = "Check now"\n',
        env=["OLD_TOKEN"],
    )
    mkt.add_marketplace(store, "demo", str(source))
    first = mkt.install_plugin(store, "demo-ext", trust_external=True)
    first_snapshot = store.home / first["path"]
    assert first_snapshot.is_dir()
    old_active_path = first["path"]

    _write_plugin(
        source,
        version="0.2.0",
        manifest_extra=(
            'requires = ["actions.long_poll"]\n\n'
            '[scopes]\nsubmit = ["files", "statements"]\n\n'
            '[settings]\nfolder = { type = "string", default = "All" }\n'
            'mark_seen = { type = "boolean", default = false }\n\n'
            '[limits]\nmax_pending = 10\n'
        ),
        actions='[[actions]]\nid = "check_now"\nlabel = "Check mail now"\n',
        command=["python3", "run.py"],
        env=["NEW_TOKEN"],
        runner_extra={"timeout": 30},
    )
    mkt.update_marketplace(store, "demo")
    preview = mkt.plugin_update_preview(store, "demo-ext")
    assert preview["version_changed"] is True and preview["up_to_date"] is False
    assert preview["manifest"]["changed"] is True
    diff = preview["manifest"]["diff"]
    assert diff["requires"]["added"] == ["actions.long_poll"]
    assert diff["scopes"] == {
        "added": ["submit:statements"],
        "removed": ["read:prices"],
    }
    assert diff["settings"]["added"] == ["mark_seen"]
    assert diff["settings"]["removed"] == ["port"]
    assert diff["settings"]["changed"] == ["folder"]
    assert diff["actions"]["changed"] == ["check_now"]
    assert diff["limits"]["changed"] == ["max_pending"]
    assert preview["runner"]["changed"] is True
    assert preview["runner"]["diff"]["env"] == {
        "added": ["NEW_TOKEN"],
        "removed": ["OLD_TOKEN"],
    }
    assert preview["runner"]["diff"]["other_changed"] == ["timeout"]
    # Preview is read-only.
    assert mkt.installed_plugins(store)[0]["version"] == "0.1.0"
    assert old_active_path in mkt.installed_plugins(store)[0]["path"]

    mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    bundle = store.load()["plugins"]["demo-ext"]
    assert bundle["active"]["version"] == "0.2.0"
    assert [item["version"] for item in bundle["history"]] == ["0.1.0"]
    assert (store.home / old_active_path).is_dir()
    mkt.finalize_plugin_activation(store, "demo-ext")
    assert store.load()["plugins"]["demo-ext"]["active"]["activation_status"] == "ok"

    # Third and fourth snapshots keep active + two previous; pruning waits for finalize.
    for version in ("0.3.0", "0.4.0"):
        _write_plugin(source, version=version, manifest_extra='[scopes]\nsubmit = ["files"]\n')
        mkt.update_marketplace(store, "demo")
        mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
        if version == "0.3.0":
            mkt.finalize_plugin_activation(store, "demo-ext")
        else:
            bundle = store.load()["plugins"]["demo-ext"]
            assert [item["version"] for item in bundle["history"]] == ["0.1.0", "0.2.0", "0.3.0"]
            assert (store.home / old_active_path).is_dir()
            mkt.finalize_plugin_activation(store, "demo-ext")
    bundle = store.load()["plugins"]["demo-ext"]
    assert bundle["active"]["version"] == "0.4.0"
    assert [item["version"] for item in bundle["history"]] == ["0.2.0", "0.3.0"]
    assert not (store.home / old_active_path).exists()
    assert all((store.home / item["path"]).is_dir() for item in [bundle["active"], *bundle["history"]])

    rolled = mkt.rollback_plugin(store, "demo-ext")
    assert rolled["version"] == "0.3.0"
    bundle = store.load()["plugins"]["demo-ext"]
    assert [item["version"] for item in bundle["history"]] == ["0.2.0", "0.4.0"]
    assert (store.home / bundle["history"][-1]["path"]).is_dir()
    mkt.finalize_plugin_activation(store, "demo-ext")
    with pytest.raises(RunnerError, match="already active"):
        mkt.rollback_plugin(store, "demo-ext", to=rolled["digest"])
    with pytest.raises(RunnerError, match="No previous snapshot"):
        mkt.rollback_plugin(store, "demo-ext", to="9.9.9")
    old_digest = bundle["history"][-1]["digest"]
    rolled_again = mkt.rollback_plugin(store, "demo-ext", to=old_digest)
    assert rolled_again["version"] == "0.4.0"

    all_snapshots = [
        store.home / item["path"]
        for bundle in [store.load()["plugins"]["demo-ext"]]
        for item in [bundle["active"], *bundle["history"]]
    ]
    assert all(path.is_dir() for path in all_snapshots)
    mkt.uninstall_plugin(store, "demo-ext")
    assert "demo-ext" not in store.load()["plugins"]
    assert not (store.home / "plugins" / "demo-ext").exists()


def test_version_only_manifest_bump_is_not_a_manifest_change(tmp_path: Path):
    store = _store(tmp_path)
    source = tmp_path / "market"
    manifest = '[scopes]\nsubmit = ["files"]\n'
    _write_plugin(source, version="0.1.0", manifest_extra=manifest)
    mkt.add_marketplace(store, "demo", str(source))
    mkt.install_plugin(store, "demo-ext", trust_external=True)
    _write_plugin(source, version="0.1.1", manifest_extra=manifest)
    mkt.update_marketplace(store, "demo")
    preview = mkt.plugin_update_preview(store, "demo-ext")
    assert preview["manifest"]["changed"] is False
    assert preview["manifest"]["version_only"] is True
    assert preview["version_changed"] is True


def test_preview_warns_on_source_change_and_trust_downgrade(tmp_path: Path, monkeypatch):
    from chavanni_runner import config as runner_config

    store = _store(tmp_path)
    source_a = tmp_path / "official-a"
    _write_plugin(source_a, version="0.1.0")
    monkeypatch.setenv(runner_config.ENV_OFFICIAL_MARKETPLACE_URL, str(source_a))
    monkeypatch.setenv(runner_config.ENV_TRUST_OFFICIAL_MARKETPLACE, "1")
    mkt.ensure_official_marketplace(store)
    mkt.refresh_official_marketplace(store)
    rec = mkt.install_plugin(store, "demo-ext")
    assert rec["official"] is True and rec["trusted"] is True
    source_b = tmp_path / "official-b-untrusted"
    _write_plugin(source_b, version="0.2.0")
    monkeypatch.setenv(runner_config.ENV_OFFICIAL_MARKETPLACE_URL, str(source_b))
    monkeypatch.setenv(runner_config.ENV_TRUST_OFFICIAL_MARKETPLACE, "0")
    mkt.ensure_official_marketplace(store)
    mkt.refresh_official_marketplace(store)
    preview = mkt.plugin_update_preview(store, "demo-ext")
    assert preview["source_changed"] is True
    assert preview["trust_downgrade"] is True
    assert preview["trust_required"] is True
    with pytest.raises(RunnerError, match="trust"):
        mkt.install_plugin(store, "demo-ext", upgrade=True)
    upgraded = mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    assert upgraded["official"] is True and upgraded["trusted"] is False


def test_corrupt_missing_or_tampered_snapshot_blocks_rollback(tmp_path: Path):
    store = _store(tmp_path)
    source = tmp_path / "market"
    _write_plugin(source, version="0.1.0", manifest_extra='[scopes]\nsubmit = ["files"]\n')
    mkt.add_marketplace(store, "demo", str(source))
    mkt.install_plugin(store, "demo-ext", trust_external=True)
    _write_plugin(source, version="0.2.0", manifest_extra='[scopes]\nsubmit = ["files"]\n')
    mkt.update_marketplace(store, "demo")
    mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    bundle = store.load()["plugins"]["demo-ext"]
    old = bundle["history"][0]
    old_path = store.home / old["path"]
    # Added ignored-name symlinks/content and tampered retained code must not be activated.
    link = old_path / "node_modules"
    link.symlink_to("/etc")
    with pytest.raises(RunnerError, match="symbolic link"):
        mkt.rollback_plugin(store, "demo-ext")
    link.unlink()
    extra_pyc = old_path / "evil.pyc"
    extra_pyc.write_bytes(b"fake")
    with pytest.raises(RunnerError, match="unexpected cache/content"):
        mkt.rollback_plugin(store, "demo-ext")
    extra_pyc.unlink()
    old_script = old_path / "plugin.py"
    old_script.write_text("print('tampered')\n")
    with pytest.raises(RunnerError, match="integrity"):
        mkt.rollback_plugin(store, "demo-ext")
    assert store.load()["plugins"]["demo-ext"]["active"]["version"] == "0.2.0"
    # A symlink inside a retained snapshot is also rejected by digest verification.
    old_script.unlink()
    old_script.symlink_to("/etc/hosts")
    with pytest.raises(RunnerError, match="symbolic link"):
        mkt.rollback_plugin(store, "demo-ext")
    import shutil

    shutil.rmtree(old_path)
    with pytest.raises(RunnerError, match="missing"):
        mkt.rollback_plugin(store, "demo-ext")


def test_reinstall_after_rollback_deduplicates_history(tmp_path: Path):
    store = _store(tmp_path)
    source = tmp_path / "market"
    manifest = '[scopes]\nsubmit = ["files"]\n'
    _write_plugin(source, version="0.1.0", manifest_extra=manifest)
    mkt.add_marketplace(store, "demo", str(source))
    mkt.install_plugin(store, "demo-ext", trust_external=True)
    _write_plugin(source, version="0.2.0", manifest_extra=manifest)
    mkt.update_marketplace(store, "demo")
    mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    mkt.finalize_plugin_activation(store, "demo-ext")
    mkt.rollback_plugin(store, "demo-ext")
    mkt.finalize_plugin_activation(store, "demo-ext")
    # Go forward to the retained v0.2 snapshot again.
    mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    mkt.finalize_plugin_activation(store, "demo-ext")
    bundle = store.load()["plugins"]["demo-ext"]
    assert bundle["active"]["version"] == "0.2.0"
    assert [item["version"] for item in bundle["history"]] == ["0.1.0"]
    assert store.load()["plugins"]["demo-ext"]["history"][0]["path"] != bundle["active"]["path"]
    mkt.rollback_plugin(store, "demo-ext")
    assert store.load()["plugins"]["demo-ext"]["active"]["version"] == "0.1.0"


def test_post_replace_state_save_failure_preserves_referenced_snapshot(
    tmp_path: Path, monkeypatch
):
    store = _store(tmp_path)
    source = tmp_path / "market"
    manifest = '[scopes]\nsubmit = ["files"]\n'
    _write_plugin(source, version="0.1.0", manifest_extra=manifest)
    mkt.add_marketplace(store, "demo", str(source))
    mkt.install_plugin(store, "demo-ext", trust_external=True)
    _write_plugin(source, version="0.2.0", manifest_extra=manifest)
    mkt.update_marketplace(store, "demo")
    original_save = store._save_locked

    def save_then_raise(state):
        original_save(state)
        raise OSError("directory fsync failed after replace")

    monkeypatch.setattr(store, "_save_locked", save_then_raise)
    with pytest.raises(OSError):
        mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    monkeypatch.setattr(store, "_save_locked", original_save)
    bundle = store.load()["plugins"]["demo-ext"]
    assert bundle["active"]["version"] == "0.2.0"
    assert (store.home / bundle["active"]["path"]).is_dir()
    assert bundle["history"][0]["version"] == "0.1.0"
    assert (store.home / bundle["history"][0]["path"]).is_dir()


def test_preview_restart_only_running_services_and_blocks_mode_change(tmp_path: Path):
    from chavanni_runner import instances

    store = _store(tmp_path)
    source = tmp_path / "market"
    manifest = '[scopes]\nsubmit = ["files"]\n'
    _write_plugin(source, version="0.1.0", manifest_extra=manifest)
    mkt.add_marketplace(store, "demo", str(source))
    mkt.install_plugin(store, "demo-ext", trust_external=True)
    instance = instances.add_instance(
        store,
        name="Stopped service",
        plugin_id="demo-ext",
        chavanni_url="http://127.0.0.1:8765",
        extension_id="demo-ext",
        token="chv_test_token",
    )
    _write_plugin(source, version="0.2.0", manifest_extra=manifest)
    mkt.update_marketplace(store, "demo")
    preview = mkt.plugin_update_preview(store, "demo-ext")
    assert preview["restart_required"] is False
    assert preview["affected_instances"] == []
    # Changing service -> tool while an extension still uses the plugin is blocked.
    _write_plugin(source, version="0.3.0", manifest_extra=manifest, mode="tool")
    mkt.update_marketplace(store, "demo")
    blocked = mkt.plugin_update_preview(store, "demo-ext")
    assert blocked["mode_changed"] is True
    assert blocked["blocked_reason"]
    assert blocked["affected_instances"] == []
    with pytest.raises(RunnerError, match="Cannot change plugin"):
        mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    instances.remove_instance(store, instance["id"])
    tool = mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    assert tool["mode"] == "tool"


def test_legacy_record_source_backfill_detects_official_source_change(
    tmp_path: Path, monkeypatch
):
    from chavanni_runner import config as runner_config
    from chavanni_runner import store as store_module

    store = _store(tmp_path)
    source_a = tmp_path / "official-a"
    _write_plugin(source_a, version="0.1.0")
    monkeypatch.setenv(runner_config.ENV_OFFICIAL_MARKETPLACE_URL, str(source_a))
    monkeypatch.setenv(runner_config.ENV_TRUST_OFFICIAL_MARKETPLACE, "1")
    mkt.ensure_official_marketplace(store)
    mkt.refresh_official_marketplace(store)
    rec = mkt.install_plugin(store, "demo-ext")
    state = store.load()
    legacy_rec = dict(rec)
    legacy_rec.pop("marketplace_source", None)
    legacy = {
        "schema": store_module.LEGACY_STATE_SCHEMA,
        "official_marketplace": state["official_marketplace"],
        "marketplaces": [],
        "plugins": [legacy_rec],
        "instances": [],
    }
    store.state_path.write_text(json.dumps(legacy))
    source_b = tmp_path / "official-b"
    _write_plugin(source_b, version="0.2.0")
    monkeypatch.setenv(runner_config.ENV_OFFICIAL_MARKETPLACE_URL, str(source_b))
    mkt.ensure_official_marketplace(store)
    mkt.refresh_official_marketplace(store)
    preview = mkt.plugin_update_preview(store, "demo-ext")
    assert preview["current"]["marketplace_source"] == str(source_a)
    assert preview["source_changed"] is True


def test_preview_confirmation_binding_and_finalize_expected_identity(tmp_path: Path):
    store = _store(tmp_path)
    source = tmp_path / "market"
    manifest = '[scopes]\nsubmit = ["files"]\n'
    _write_plugin(source, version="0.1.0", manifest_extra=manifest)
    mkt.add_marketplace(store, "demo", str(source))
    mkt.install_plugin(store, "demo-ext", trust_external=True)
    with pytest.raises(RunnerError, match="changed before it could be finalized"):
        mkt.finalize_plugin_activation(store, "demo-ext", expected_digest="f" * 64)
    assert store.load()["plugins"]["demo-ext"]["active"]["activation_status"] == "active"
    _write_plugin(source, version="0.2.0", manifest_extra=manifest)
    mkt.update_marketplace(store, "demo")
    preview = mkt.plugin_update_preview(store, "demo-ext")
    target = preview["target"]
    _write_plugin(source, version="0.3.0", manifest_extra=manifest)
    mkt.update_marketplace(store, "demo")
    with pytest.raises(RunnerError, match="changed since the preview"):
        mkt.install_plugin(
            store,
            "demo-ext",
            trust_external=True,
            upgrade=True,
            expected_digest=target["digest"],
            expected_marketplace=target["marketplace"],
            expected_source=target["marketplace_source"],
            expected_official=target["official"],
            expected_trusted=target["trusted"],
        )
    assert store.load()["plugins"]["demo-ext"]["active"]["version"] == "0.1.0"
    fresh = mkt.plugin_update_preview(store, "demo-ext")
    fresh_target = fresh["target"]
    upgraded = mkt.install_plugin(
        store,
        "demo-ext",
        trust_external=True,
        upgrade=True,
        expected_digest=fresh_target["digest"],
        expected_marketplace=fresh_target["marketplace"],
        expected_source=fresh_target["marketplace_source"],
        expected_official=fresh_target["official"],
        expected_trusted=fresh_target["trusted"],
    )
    assert upgraded["version"] == "0.3.0"


def test_preview_noop_does_not_report_restarts(tmp_path: Path):
    from chavanni_runner import instances

    store = _store(tmp_path)
    source = tmp_path / "market"
    manifest = '[scopes]\nsubmit = ["files"]\n'
    _write_plugin(source, version="0.1.0", manifest_extra=manifest)
    mkt.add_marketplace(store, "demo", str(source))
    mkt.install_plugin(store, "demo-ext", trust_external=True)
    instance = instances.add_instance(
        store,
        name="Running service",
        plugin_id="demo-ext",
        chavanni_url="http://127.0.0.1:8765",
        extension_id="demo-ext",
        token="chv_test_token",
    )
    instances.set_desired_state(store, instance["id"], "running")
    preview = mkt.plugin_update_preview(store, "demo-ext")
    assert preview["up_to_date"] is True
    assert preview["restart_required"] is False
    assert preview["affected_instances"] == []


def test_rollback_blocks_mode_change_while_instances_exist(tmp_path: Path):
    from chavanni_runner import instances

    store = _store(tmp_path)
    source = tmp_path / "market"
    manifest = '[scopes]\nsubmit = ["files"]\n'
    _write_plugin(source, version="0.1.0", manifest_extra=manifest, mode="service")
    mkt.add_marketplace(store, "demo", str(source))
    mkt.install_plugin(store, "demo-ext", trust_external=True)
    _write_plugin(source, version="0.2.0", manifest_extra=manifest, mode="tool")
    mkt.update_marketplace(store, "demo")
    mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    instance = instances.add_instance(
        store,
        name="Tool instance",
        plugin_id="demo-ext",
        chavanni_url="http://127.0.0.1:8765",
        extension_id="demo-ext",
        token="chv_test_token",
    )
    with pytest.raises(RunnerError, match="Cannot change plugin"):
        mkt.rollback_plugin(store, "demo-ext")
    assert store.load()["plugins"]["demo-ext"]["active"]["version"] == "0.2.0"
    instances.remove_instance(store, instance["id"])
    rolled = mkt.rollback_plugin(store, "demo-ext")
    assert rolled["version"] == "0.1.0" and rolled["mode"] == "service"


def test_preview_confirmation_rejects_stale_current_snapshot(tmp_path: Path):
    store = _store(tmp_path)
    source = tmp_path / "market"
    manifest = '[scopes]\nsubmit = ["files"]\n'
    _write_plugin(source, version="0.1.0", manifest_extra=manifest)
    mkt.add_marketplace(store, "demo", str(source))
    first = mkt.install_plugin(store, "demo-ext", trust_external=True)
    _write_plugin(source, version="0.2.0", manifest_extra=manifest)
    mkt.update_marketplace(store, "demo")
    preview = mkt.plugin_update_preview(store, "demo-ext")
    target = preview["target"]
    expected_current = {
        "expected_current_digest": first["digest"],
        "expected_current_version": first["version"],
        "expected_current_marketplace": first["marketplace"],
        "expected_current_source": first["marketplace_source"],
    }
    # Another operation activates the target while the old preview (with old current) is open.
    mkt.install_plugin(store, "demo-ext", trust_external=True, upgrade=True)
    with pytest.raises(RunnerError, match="installed plugin changed since the preview"):
        mkt.install_plugin(
            store,
            "demo-ext",
            trust_external=True,
            upgrade=True,
            expected_digest=target["digest"],
            expected_marketplace=target["marketplace"],
            expected_source=target["marketplace_source"],
            expected_official=target["official"],
            expected_trusted=target["trusted"],
            **expected_current,
        )
    assert store.load()["plugins"]["demo-ext"]["active"]["version"] == "0.2.0"
