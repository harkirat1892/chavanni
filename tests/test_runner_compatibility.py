from __future__ import annotations

import contextlib
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

from chavanni_runner import cli
from chavanni_runner import marketplace as mkt
from chavanni_runner.server import RunnerServer
from chavanni_runner.store import RunnerStore

pytestmark = pytest.mark.runner_http


class _BufferedTextStream(io.TextIOBase):
    def __init__(self, sink: io.StringIO, *, line_buffered: bool) -> None:
        self.sink = sink
        self.line_buffered = line_buffered
        self.parts: list[str] = []

    def write(self, value: str) -> int:
        if self.line_buffered:
            self.sink.write(value)
        else:
            self.parts.append(value)
        return len(value)

    def flush(self) -> None:
        for part in self.parts:
            self.sink.write(part)
        self.parts.clear()


def _manifest(version: str, scopes: str = 'submit = ["files"]', requires: str = "") -> str:
    lines = ['id = "demo-ext"', f'version = "{version}"', 'contract = "chavanni/1"']
    if requires:
        lines.append(requires)
    lines += ["", "[scopes]", scopes]
    return "\n".join(lines) + "\n"


def _write_market(root: Path, version: str, *, scopes: str = 'submit = ["files"]', requires: str = ""):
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
                        "id": "demo-ext",
                        "name": "Demo extension",
                        "version": version,
                        "description": "demo",
                        "path": "extensions/demo",
                    }
                ],
            }
        )
    )
    (plugin / "chavanni-extension.toml").write_text(
        _manifest(version, scopes=scopes, requires=requires)
    )
    (plugin / "runner.json").write_text(
        json.dumps(
            {
                "schema": "chavanni-runner-plugin/1",
                "mode": "service",
                "command": ["python3", "plugin.py", "--listen"],
                "env": [],
            }
        )
    )
    (plugin / "plugin.py").write_text(f"print('{version}')\n")


class _FakeChavanni:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state
        self.requests: list[dict[str, Any]] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:  # noqa: N802
                owner.requests.append(
                    {
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                        "contract": self.headers.get("Chavanni-Contract"),
                        "extension": self.headers.get("Chavanni-Extension"),
                    }
                )
                status = int(owner.state.get("status", 200))
                body = owner.state.get("body", {"detail": "Not Found"})
                raw = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        if getattr(self, "_closed", False):
            return
        self._closed = True
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3.0)


@contextlib.contextmanager
def _chavanni(state: dict[str, Any]):
    fake = _FakeChavanni(state)
    try:
        yield fake
    finally:
        fake.close()


def _start_server(tmp_path: Path):
    store = RunnerStore(tmp_path / "home")
    server = RunnerServer(
        store,
        port=0,
        auto_refresh_official=False,
        supervisor_options={"restart_base": 0.05, "restart_max": 0.2, "max_restarts": 2},
    )
    server.start_background()
    return store, server


def _client(server: RunnerServer) -> httpx.Client:
    return httpx.Client(
        base_url=server.base_url,
        headers={"Authorization": f"Bearer {server.token}"},
        timeout=10.0,
    )


def _prepare_instance(client: httpx.Client, url: str) -> dict[str, Any]:
    r = client.post(
        "/api/instances",
        json={
            "name": "Demo connection",
            "plugin_id": "demo-ext",
            "chavanni_url": url,
            "extension_id": "demo-ext",
            "token": "chv_demo_secret_token",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_runner_canonical_hash_matches_core_manifest_hash() -> None:
    from chavanni.core.extensions.manifest import manifest_canonical_hash, parse_manifest

    text = _manifest("0.2.0", scopes='submit = ["files", "statements"]', requires='requires = ["actions.long_poll"]')
    runner = mkt.manifest_compatibility_info(text)
    core = parse_manifest(text)
    assert runner["manifest_sha256"] == manifest_canonical_hash(core)
    assert runner["requires"] == ["actions.long_poll"]
    assert runner["scopes"] == ["submit:files", "submit:statements"]


def test_preview_and_upgrade_block_missing_feature(tmp_path: Path) -> None:
    store, server = _start_server(tmp_path)
    source = tmp_path / "market"
    _write_market(source, "0.1.0")
    state: dict[str, Any] = {
        "status": 200,
        "body": {"contracts": ["chavanni/1"], "features": [], "manifest_sha256": "", "pending_scopes": []},
    }
    try:
        with _client(server) as client:
            assert client.post("/api/marketplaces", json={"name": "demo", "source": str(source)}).status_code == 201
            assert client.post("/api/plugins/demo-ext/install", json={"trust": True}).status_code == 200
            with _chavanni(state) as fake:
                _prepare_instance(client, fake.url)
                _write_market(source, "0.2.0", requires='requires = ["actions.long_poll"]')
                target_hash = mkt.manifest_compatibility_info(
                    mkt._find_plugin_source(store, store.load(), "demo-ext", "demo")["manifest_toml"]
                )["manifest_sha256"]
                assert client.post("/api/marketplaces/demo/update", json={}).status_code == 200
                state["body"]["manifest_sha256"] = target_hash
                preview = client.get("/api/plugins/demo-ext/preview?marketplace=demo").json()
                assert preview["compatibility"]["status"] == "blocked"
                assert preview["compatibility"]["missing_features"] == ["actions.long_poll"]
                blocked = client.post(
                    "/api/plugins/demo-ext/upgrade", json={"trust": True, "marketplace": "demo"}
                )
                assert blocked.status_code == 400
                assert "actions.long_poll" in blocked.json()["error"]
                active = client.get("/api/plugins").json()["installed"][0]
                assert active["version"] == "0.1.0"
                assert active.get("pending_update") is None
                assert mkt.get_pending_update(store, "demo-ext") is None
                assert fake.requests and fake.requests[-1]["path"] == "/api/ext/connection"
                assert fake.requests[-1]["authorization"] == "Bearer chv_demo_secret_token"
                assert fake.requests[-1]["contract"] == "chavanni/1"
                assert fake.requests[-1]["extension"] == "demo-ext/0.2.0"
    finally:
        server.stop()


def test_manifest_and_scope_mismatch_stage_then_check_and_activate(tmp_path: Path, capsys) -> None:
    store, server = _start_server(tmp_path)
    source = tmp_path / "market"
    _write_market(source, "0.1.0")
    with _client(server) as client:
        assert client.post("/api/marketplaces", json={"name": "demo", "source": str(source)}).status_code == 201
        assert client.post("/api/plugins/demo-ext/install", json={"trust": True}).status_code == 200
        old_hash = mkt.manifest_compatibility_info(_manifest("0.1.0"))["manifest_sha256"]
        new_manifest = _manifest(
            "0.2.0", scopes='submit = ["files"]\npublish = ["cards"]'
        )
        new_hash = mkt.manifest_compatibility_info(new_manifest)["manifest_sha256"]
        assert "publish:reports" in mkt.manifest_compatibility_info(new_manifest)["scopes"]
        state: dict[str, Any] = {
            "status": 200,
            "body": {
                "contracts": ["chavanni/1"],
                "features": [],
                "manifest_sha256": old_hash,
                "pending_scopes": [],
            },
        }
        try:
            with _chavanni(state) as fake:
                _prepare_instance(client, fake.url)
                _write_market(
                    source, "0.2.0", scopes='submit = ["files"]\npublish = ["cards"]'
                )
                assert client.post("/api/marketplaces/demo/update", json={}).status_code == 200
                preview = client.get("/api/plugins/demo-ext/preview?marketplace=demo").json()
                assert preview["compatibility"]["status"] == "needs_manifest"

                first = client.post(
                    "/api/plugins/demo-ext/upgrade", json={"trust": True, "marketplace": "demo"}
                )
                assert first.status_code == 200, first.text
                body = first.json()
                assert body["changed"] is False and body["staged"]["reason"] == "needs_manifest"
                assert body["plugin"]["version"] == "0.1.0"
                pending = mkt.get_pending_update(store, "demo-ext")
                assert pending and pending["target"]["version"] == "0.2.0"
                assert "0.2.0" in pending["target_manifest_toml"]
                assert pending["current"]["version"] == "0.1.0"
                assert mkt.installed_plugins(store)[0]["version"] == "0.1.0"
                # The CLI prints the staged target manifest even if the marketplace moved on.
                _write_market(source, "0.3.0")
                assert client.post("/api/marketplaces/demo/update", json={}).status_code == 200
                capsys.readouterr()
                assert cli.main(
                    ["--home", str(store.home), "--port", str(server.port), "plugin", "manifest", "demo-ext"]
                ) == 0
                out = capsys.readouterr().out
                assert 'version = "0.2.0"' in out and "0.3.0" not in out
                _write_market(
                    source, "0.2.0", scopes='submit = ["files"]\npublish = ["cards"]'
                )
                assert client.post("/api/marketplaces/demo/update", json={}).status_code == 200

                # Owner updates the manifest; new scope is still pending approval.
                state["body"]["manifest_sha256"] = new_hash
                state["body"]["pending_scopes"] = ["publish:reports"]
                target = pending["target"]
                current = pending["current"]
                expected = {
                    "trust": True,
                    "upgrade": True,
                    "marketplace": "demo",
                    "expected_digest": target["digest"],
                    "expected_marketplace": target["marketplace"],
                    "expected_source": target["marketplace_source"],
                    "expected_official": target["official"],
                    "expected_trusted": target["trusted"],
                    "expected_current_digest": current["digest"],
                    "expected_current_version": current["version"],
                    "expected_current_marketplace": current["marketplace"],
                    "expected_current_source": current["marketplace_source"],
                }
                second = client.post("/api/plugins/demo-ext/upgrade", json=expected)
                assert second.status_code == 200, second.text
                assert second.json()["staged"]["reason"] == "needs_scopes"
                assert second.json()["plugin"]["version"] == "0.1.0"
                pending2 = mkt.get_pending_update(store, "demo-ext")
                pending2_target = pending2["target"]
                pending2_current = pending2["current"]
                expected.update(
                    expected_digest=pending2_target["digest"],
                    expected_current_digest=pending2_current["digest"],
                    expected_current_version=pending2_current["version"],
                )

                # Owner approves the new scope; Check & activate now switches the snapshot.
                state["body"]["pending_scopes"] = []
                activated = client.post("/api/plugins/demo-ext/upgrade", json=expected)
                assert activated.status_code == 200, activated.text
                activated_data = activated.json()
                assert activated_data["changed"] is True
                assert activated_data["plugin"]["version"] == "0.2.0"
                assert activated_data["plugin"]["compatibility"]["status"] == "ok"
                assert mkt.get_pending_update(store, "demo-ext") is None
                history = client.get("/api/plugins/demo-ext/history").json()["history"]
                assert [item["version"] for item in history] == ["0.2.0", "0.1.0"]
                # Repeating the now-current update is a no-op.
                noop = client.post("/api/plugins/demo-ext/upgrade", json={"trust": True, "marketplace": "demo"})
                assert noop.status_code == 200
                assert noop.json()["changed"] is False and noop.json()["staged"] is None
        finally:
            server.stop()


def test_old_chavanni_and_unreachable_allow_unverified_updates(tmp_path: Path, capsys) -> None:
    store, server = _start_server(tmp_path)
    source = tmp_path / "market"
    _write_market(source, "0.1.0")
    with _client(server) as client:
        assert client.post("/api/marketplaces", json={"name": "demo", "source": str(source)}).status_code == 201
        assert client.post("/api/plugins/demo-ext/install", json={"trust": True}).status_code == 200
        state: dict[str, Any] = {"status": 404, "body": {"detail": "Not Found"}}
        with _chavanni(state) as fake:
            _prepare_instance(client, fake.url)
            _write_market(source, "0.2.0")
            assert client.post("/api/marketplaces/demo/update", json={}).status_code == 200
            res = client.post("/api/plugins/demo-ext/upgrade", json={"trust": True, "marketplace": "demo"})
            assert res.status_code == 200, res.text
            plugin = res.json()["plugin"]
            assert plugin["version"] == "0.2.0"
            assert plugin["compatibility"]["status"] == "unverified"
            assert any("older" in warning.lower() for warning in plugin["compatibility"]["warnings"])

            # Old Chavanni cannot satisfy a required feature.
            _write_market(source, "0.3.0", requires='requires = ["actions.long_poll"]')
            assert client.post("/api/marketplaces/demo/update", json={}).status_code == 200
            blocked = client.post("/api/plugins/demo-ext/upgrade", json={"trust": True, "marketplace": "demo"})
            assert blocked.status_code == 400
            assert "actions.long_poll" in blocked.json()["error"]

    # Fake Chavanni is now stopped, so rollback preflight warns/allows and marks unverified.
    capsys.readouterr()
    assert cli.main(
        ["--home", str(store.home), "--port", str(server.port), "plugin", "rollback", "demo-ext", "--to", "0.1.0"]
    ) == 0
    rollback_out = capsys.readouterr().out
    assert "Compatibility: unverified" in rollback_out
    assert "Warning:" in rollback_out
    active = mkt.installed_plugins(store)[0]
    assert active["version"] == "0.1.0"
    assert active["compatibility"]["status"] == "unverified"
    server.stop()


def test_rollback_blocks_missing_feature_and_allows_unreachable(tmp_path: Path) -> None:
    store, server = _start_server(tmp_path)
    source = tmp_path / "market"
    manifest_req = 'requires = ["actions.long_poll"]'
    _write_market(source, "0.1.0", requires=manifest_req)
    state: dict[str, Any] = {
        "status": 200,
        "body": {
            "contracts": ["chavanni/1"],
            "features": ["actions.long_poll"],
            "manifest_sha256": "",
            "pending_scopes": [],
        },
    }
    try:
        with _client(server) as client:
            assert client.post("/api/marketplaces", json={"name": "demo", "source": str(source)}).status_code == 201
            assert client.post("/api/plugins/demo-ext/install", json={"trust": True}).status_code == 200
            with _chavanni(state) as fake:
                _prepare_instance(client, fake.url)
                _write_market(source, "0.2.0", requires=manifest_req)
                v2_hash = mkt.manifest_compatibility_info(_manifest("0.2.0", requires=manifest_req))["manifest_sha256"]
                assert client.post("/api/marketplaces/demo/update", json={}).status_code == 200
                state["body"]["manifest_sha256"] = v2_hash
                upgraded = client.post("/api/plugins/demo-ext/upgrade", json={"trust": True, "marketplace": "demo"})
                assert upgraded.status_code == 200, upgraded.text
                assert upgraded.json()["plugin"]["version"] == "0.2.0"
                # Remove the feature; rollback must block while the Chavanni is reachable.
                state["body"]["features"] = []
                blocked = client.post("/api/plugins/demo-ext/rollback", json={})
                assert blocked.status_code == 400
                assert "actions.long_poll" in blocked.json()["error"]
                assert mkt.installed_plugins(store)[0]["version"] == "0.2.0"
            # Fake server stopped -> unreachable rollback warnings/allowed.
            rolled = client.post("/api/plugins/demo-ext/rollback", json={})
            assert rolled.status_code == 200, rolled.text
            assert rolled.json()["plugin"]["version"] == "0.1.0"
            assert rolled.json()["plugin"]["compatibility"]["status"] == "unverified"
    finally:
        server.stop()


def test_cli_prints_compatibility_warnings_before_restart_error(monkeypatch, capsys) -> None:
    payload = {
        "plugin": {
            "id": "demo-ext",
            "version": "0.2.0",
            "compatibility": {
                "status": "unverified",
                "warnings": ["connection refused"],
            },
        },
        "restart_errors": [{"id": "demo-1", "error": "restart failed"}],
    }
    monkeypatch.setattr(cli, "_request", lambda *args, **kwargs: payload)
    for command in (["plugin", "upgrade", "demo-ext", "--trust"], ["plugin", "rollback", "demo-ext"]):
        capsys.readouterr()
        assert cli.main(["--home", "/tmp/ignored", "--port", "4310", *command]) == 1
        captured = capsys.readouterr()
        assert "Compatibility: unverified" in captured.out
        assert "Warning: connection refused" in captured.out
        assert "Restart failed" in captured.err
        sink = io.StringIO()
        stdout = _BufferedTextStream(sink, line_buffered=False)
        stderr = _BufferedTextStream(sink, line_buffered=True)
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            assert cli.main(["--home", "/tmp/ignored", "--port", "4310", *command]) == 1
        stdout.flush()
        stderr.flush()
        text = sink.getvalue()
        assert text.index("Warning: connection refused") < text.index("Restart failed")
