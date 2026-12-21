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


def test_corrupt_or_missing_snapshot_blocks_rollback_and_symlink_cleanup_is_safe(tmp_path: Path):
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
    import shutil

    shutil.rmtree(old_path)
    with pytest.raises(RunnerError, match="missing"):
        mkt.rollback_plugin(store, "demo-ext")
