from __future__ import annotations

import json
import os
import signal
import stat
import sys
import time
from pathlib import Path

import httpx
import pytest

from chavanni_runner import cli
from chavanni_runner.server import RunnerServer
from chavanni_runner.store import RunnerError, RunnerStore
from chavanni_runner.supervisor import Supervisor

pytestmark = pytest.mark.runner_http

def _market_source(root: Path, *, mode: str = "service", script: str | None = None, env=None):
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
                        "version": "0.1.0",
                        "description": "demo",
                        "path": "extensions/demo",
                    }
                ],
            }
        )
    )
    (plugin / "chavanni-extension.toml").write_text(
        'id = "demo-ext"\nversion = "0.1.0"\ncontract = "chavanni/1"\n'
    )
    meta = {
        "schema": "chavanni-runner-plugin/1",
        "mode": mode,
        "command": ["python3", "plugin.py"],
        "env": list(env or []),
    }
    if mode == "tool":
        meta["usage"] = "plugin.py [arguments]"
    (plugin / "runner.json").write_text(json.dumps(meta))
    if script is None:
        if mode == "service":
            script = (
                "import os, sys, time\n"
                "print('TOKEN=' + os.environ.get('DEMO_TOKEN', '') + "
                "' URL=' + os.environ.get('CHAVANNI_URL', '') + "
                "' EXT=' + os.environ.get('CHAVANNI_EXTENSION_ID', ''), flush=True)\n"
                "time.sleep(60)\n"
            )
        else:
            script = "print('tool done', flush=True)\n"
    if mode == "tool" and not script.startswith("#!"):
        script = "#!/usr/bin/env python3\n" + script
    plugin_file = plugin / "plugin.py"
    plugin_file.write_text(script)
    if mode == "tool":
        plugin_file.chmod(0o755)
    return plugin


def _start_server(tmp_path: Path, **options):
    store = RunnerStore(tmp_path / "home")
    supervisor_options = {
        "restart_base": 0.05,
        "restart_max": 0.2,
        "max_restarts": 3,
        "stop_grace": 1.0,
        **options,
    }
    server = RunnerServer(
        store, port=0, supervisor_options=supervisor_options, auto_refresh_official=False
    )
    server.start_background()
    return store, server


def _client(server: RunnerServer) -> httpx.Client:
    return httpx.Client(
        base_url=server.base_url,
        headers={"Authorization": f"Bearer {server.token}"},
        timeout=5.0,
    )


def _wait(predicate, timeout: float = 5.0, interval: float = 0.05):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"condition not met; last={last!r}")


def test_http_auth_host_origin_and_instance_secrets(tmp_path: Path):
    store, server = _start_server(tmp_path)
    source = tmp_path / "market"
    _market_source(source, env=["DEMO_TOKEN"])
    try:
        with httpx.Client(base_url=server.base_url, timeout=5.0) as raw:
            assert raw.get("/api/health").status_code == 401
            assert raw.get(
                "/api/health", headers={"Authorization": "Bearer wrong"}
            ).status_code == 401
        with _client(server) as client:
            assert client.get("/api/health").json()["ok"] is True
            assert client.get("/api/health", headers={"Host": "evil.test"}).status_code == 400
            r = client.post(
                "/api/marketplaces",
                json={"name": "demo", "source": str(source)},
                headers={"Origin": "http://evil.example"},
            )
            assert r.status_code == 403
            r = client.post("/api/marketplaces", json={"name": "demo", "source": str(source)})
            assert r.status_code == 201, r.text
            r = client.post("/api/plugins/demo-ext/install", json={})
            assert r.status_code == 400 and "trust" in r.json()["error"].lower()
            r = client.post(
                "/api/plugins/demo-ext/install",
                json={"trust": True},
                headers={"Origin": server.base_url},
            )
            assert r.status_code == 200, r.text
            # Instance input validation.
            bad = client.post(
                "/api/instances",
                json={
                    "name": "Mail",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "mail-fetcher",
                    "token": "chv_secret_token_value",
                    "env": {"NOT_DECLARED": "x"},
                },
            )
            assert bad.status_code == 400 and "declared" in bad.json()["error"].lower()
            r = client.post(
                "/api/instances",
                json={
                    "name": "Mail",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765/",
                    "extension_id": "mail-fetcher",
                    "token": "chv_secret_token_value",
                    "env": {"DEMO_TOKEN": "secret_env_value"},
                },
            )
            assert r.status_code == 201, r.text
            inst = r.json()
            assert inst["id"] == "mail"
            assert inst["chavanni_url"] == "http://127.0.0.1:8765"
            assert inst["has_token"] is True
            assert inst["env_set"] == {"DEMO_TOKEN": True}
            assert "chv_secret_token_value" not in r.text
            assert "secret_env_value" not in r.text
            secret_path = store.instance_env_path("mail")
            assert stat.S_IMODE(secret_path.stat().st_mode) == 0o600
            secrets = json.loads(secret_path.read_text())
            assert secrets["CHAVANNI_TOKEN"] == "chv_secret_token_value"
            state_raw = store.state_path.read_text()
            assert "chv_secret_token_value" not in state_raw
            assert "secret_env_value" not in state_raw
            # Update secrets without echoing old/new values.
            r = client.patch(
                "/api/instances/mail",
                json={"token": "chv_new_secret_value", "env": {"DEMO_TOKEN": "new_env"}},
            )
            assert r.status_code == 200, r.text
            assert "chv_new_secret_value" not in r.text and "new_env" not in r.text
            secrets = json.loads(secret_path.read_text())
            assert secrets["CHAVANNI_TOKEN"] == "chv_new_secret_value"
            assert secrets["DEMO_TOKEN"] == "new_env"
            # Service plugins reject tool arguments.
            r = client.post("/api/instances/mail/start", json={"arguments": ["x"]})
            assert r.status_code == 400 and "tool plugins" in r.json()["error"].lower()
            # Uninstall blocked while instance exists.
            r = client.delete("/api/plugins/demo-ext")
            assert r.status_code == 400 and "used by instance" in r.json()["error"].lower()
            # Removing the instance clears state/secrets and unblocks uninstall.
            assert client.delete("/api/instances/mail").status_code == 200
            assert not secret_path.exists()
            assert client.delete("/api/plugins/demo-ext").status_code == 200
    finally:
        server.stop()


def test_service_lifecycle_log_redaction_restart_and_single_lock(tmp_path: Path):
    source = tmp_path / "market"
    _market_source(source, env=["DEMO_TOKEN"])
    store, server = _start_server(tmp_path)
    try:
        with pytest.raises(RunnerError, match="already running"):
            RunnerServer(store, port=0)
        with _client(server) as client:
            assert client.post(
                "/api/marketplaces", json={"name": "demo", "source": str(source)}
            ).status_code == 201
            assert client.post(
                "/api/plugins/demo-ext/install", json={"trust": True}
            ).status_code == 200
            r = client.post(
                "/api/instances",
                json={
                    "name": "Service One",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "mail-fetcher-2",
                    "token": "chv_token_secret_123",
                    "env": {"DEMO_TOKEN": "env_secret_456"},
                    "start": True,
                },
            )
            assert r.status_code == 201, r.text
            iid = r.json()["id"]

            def running():
                data = client.get(f"/api/instances/{iid}").json()
                return data if data["runtime"]["status"] == "running" else None

            data = _wait(running)
            pid = data["runtime"]["pid"]
            assert pid and data["runtime"]["desired_state"] == "running"
            _wait(
                lambda: "TOKEN=[redacted]" in client.get(f"/api/instances/{iid}/logs").json()["text"]
            )
            logs = client.get(f"/api/instances/{iid}/logs").json()["text"]
            assert "chv_token_secret_123" not in logs and "env_secret_456" not in logs
            assert "URL=http://127.0.0.1:8765" in logs and "EXT=mail-fetcher-2" in logs
            # Stop persists desired_state and kills the process.
            data = client.post(f"/api/instances/{iid}/stop").json()
            assert data["runtime"]["status"] == "stopped"
            assert data["desired_state"] == "stopped"
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
            # Start again and simulate a crash: supervisor restarts with backoff.
            client.post(f"/api/instances/{iid}/start")
            data = _wait(running)
            new_pid = data["runtime"]["pid"]
            os.kill(new_pid, signal.SIGKILL)
            data = _wait(
                lambda: (
                    d
                    if (d := client.get(f"/api/instances/{iid}").json())["runtime"]["status"]
                    == "running"
                    and d["runtime"]["pid"] != new_pid
                    else None
                )
            )
            assert data["runtime"]["restarts"] >= 1
            # Explicit restart replaces the process.
            old = data["runtime"]["pid"]
            data = client.post(f"/api/instances/{iid}/restart").json()
            assert data["runtime"]["status"] == "running" and data["runtime"]["pid"] != old
            # Logs survive and remain redacted.
            logs = client.get(f"/api/instances/{iid}/logs?lines=200").json()["text"]
            assert "chv_token_secret_123" not in logs and "env_secret_456" not in logs
            client.post(f"/api/instances/{iid}/stop")
    finally:
        server.stop()


def test_tool_mode_and_crash_loop_and_cli(tmp_path: Path, capsys):
    tool_source = tmp_path / "tool-market"
    _market_source(tool_source, mode="tool")
    crash_source = tmp_path / "crash-market"
    crash_root = crash_source / "extensions" / "crash"
    crash_root.mkdir(parents=True)
    (crash_source / "chavanni-marketplace.json").write_text(
        json.dumps(
            {
                "schema": "chavanni-marketplace/1",
                "id": "crash",
                "name": "Crash",
                "plugins": [
                    {
                        "id": "crash-ext",
                        "name": "Crash ext",
                        "version": "0.1.0",
                        "description": "",
                        "path": "extensions/crash",
                    }
                ],
            }
        )
    )
    (crash_root / "chavanni-extension.toml").write_text(
        'id = "crash-ext"\nversion = "0.1.0"\ncontract = "chavanni/1"\n'
    )
    (crash_root / "runner.json").write_text(
        json.dumps(
            {
                "schema": "chavanni-runner-plugin/1",
                "mode": "service",
                "command": ["python3", "plugin.py"],
                "env": [],
            }
        )
    )
    (crash_root / "plugin.py").write_text("import sys; print('boom'); sys.exit(2)\n")
    store, server = _start_server(tmp_path, max_restarts=2)
    try:
        with _client(server) as client:
            client.post("/api/marketplaces", json={"name": "tool", "source": str(tool_source)})
            client.post("/api/marketplaces", json={"name": "crash", "source": str(crash_source)})
            assert client.post("/api/plugins/demo-ext/install", json={"trust": True}).status_code == 200
            assert client.post("/api/plugins/crash-ext/install", json={"trust": True}).status_code == 200
            r = client.post(
                "/api/instances",
                json={
                    "name": "Tool Run",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "tool-ext",
                    "token": "chv_tool_token_123",
                },
            )
            tool_id = r.json()["id"]
            r = client.post(f"/api/instances/{tool_id}/start")
            assert r.status_code == 200
            _wait(
                lambda: client.get(f"/api/instances/{tool_id}").json()["runtime"]["status"]
                in ("exited", "failed")
            )
            data = client.get(f"/api/instances/{tool_id}").json()
            assert data["runtime"]["status"] == "exited" and data["runtime"]["return_code"] == 0
            time.sleep(0.2)
            assert client.get(f"/api/instances/{tool_id}").json()["runtime"]["restarts"] == 0
            assert "tool done" in client.get(f"/api/instances/{tool_id}/logs").json()["text"]
            # Crash-loop detection stops auto restarts.
            r = client.post(
                "/api/instances",
                json={
                    "name": "Crash Loop",
                    "plugin_id": "crash-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "crash-ext",
                    "token": "chv_crash_token_123",
                },
            )
            crash_id = r.json()["id"]
            client.post(f"/api/instances/{crash_id}/start")
            _wait(
                lambda: client.get(f"/api/instances/{crash_id}").json()["runtime"]["status"]
                == "crash_loop"
            )
            assert "crash loop" in client.get(f"/api/instances/{crash_id}/logs").json()["text"].lower()
        # CLI commands talk to the running daemon.
        base_args = ["--home", str(store.home), "--port", str(server.port)]
        assert cli.main([*base_args, "status"]) == 0
        assert "Instances:" in capsys.readouterr().out
        assert cli.main([*base_args, "marketplace", "list"]) == 0
        assert "chavanni-extensions" in capsys.readouterr().out
        assert cli.main([*base_args, "plugin", "list"]) == 0
        assert "demo-ext" in capsys.readouterr().out
        assert cli.main([*base_args, "plugin", "manifest", "demo-ext"]) == 0
        manifest_out = capsys.readouterr().out
        assert 'id = "demo-ext"' in manifest_out and "chavanni/1" in manifest_out
        assert cli.main([*base_args, "instance", "list"]) == 0
        out = capsys.readouterr().out
        assert "Tool Run" in out and "Crash Loop" in out
        assert cli.main([*base_args, "instance", "logs", tool_id]) == 0
        assert "tool done" in capsys.readouterr().out
    finally:
        server.stop()


def test_redactor_overlapping_secrets_and_trust_bool_validation_and_proxy_env(tmp_path: Path, monkeypatch, capsys):
    from chavanni_runner.supervisor import _StreamRedactor

    redactor = _StreamRedactor(["prefix", "prefix-private-tail"])
    out = redactor.feed(b"value prefix-") + redactor.feed(b"private-tail end\n")
    assert out == b"value [redacted] end\n"

    source = tmp_path / "market"
    _market_source(source, env=["DEMO_TOKEN"])
    store, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            client.post("/api/marketplaces", json={"name": "demo", "source": str(source)})
            r = client.post("/api/plugins/demo-ext/install", json={"trust": "false"})
            assert r.status_code == 400 and "true or false" in r.json()["error"].lower()
            r = client.post("/api/plugins/demo-ext/install", json={"trust": 1})
            assert r.status_code == 400
            assert client.post(
                "/api/plugins/demo-ext/install", json={"trust": True}
            ).status_code == 200
        # CLI must ignore HTTP(S)_PROXY for localhost API calls and send the bearer token directly.
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
        monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
        base_args = ["--home", str(store.home), "--port", str(server.port)]
        assert cli.main([*base_args, "status"]) == 0
        assert "Runner version" in capsys.readouterr().out
    finally:
        server.stop()


def test_stop_kills_descendant_process_group(tmp_path: Path):
    script = (
        "import subprocess, time\n"
        "child = subprocess.Popen(['sleep', '60'])\n"
        "print('child=' + str(child.pid), flush=True)\n"
        "time.sleep(60)\n"
    )
    source = tmp_path / "market"
    _market_source(source, script=script)
    store, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            client.post("/api/marketplaces", json={"name": "demo", "source": str(source)})
            client.post("/api/plugins/demo-ext/install", json={"trust": True})
            r = client.post(
                "/api/instances",
                json={
                    "name": "Tree",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "tree-ext",
                    "token": "chv_tree_token_123",
                    "start": True,
                },
            )
            iid = r.json()["id"]

            def child_pid():
                text = client.get(f"/api/instances/{iid}/logs").json()["text"]
                for line in text.splitlines():
                    if line.startswith("child="):
                        return int(line.split("=", 1)[1])
                return None

            pid = _wait(child_pid)
            client.post(f"/api/instances/{iid}/stop")
            _wait(
                lambda: (lambda p: _pid_gone(p))(
                    pid
                ),
                timeout=5.0,
            )
    finally:
        server.stop()


def _pid_gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return False
    except ProcessLookupError:
        return True


def test_raw_malformed_requests_and_non_ascii_auth_are_handled(tmp_path: Path):
    import socket

    _, server = _start_server(tmp_path)
    try:
        port = server.port

        def raw(request: bytes) -> bytes:
            with socket.create_connection(("127.0.0.1", port), timeout=3.0) as sock:
                sock.sendall(request)
                chunks = []
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                return b"".join(chunks)

        r = raw(
            
                b"GET /api/health HTTP/1.1\r\n"
                + f"Host: 127.0.0.1:{port}\r\n".encode()
                + b"Authorization: Bearer \xe9\r\nConnection: close\r\n\r\n"
            
        )
        assert b" 401 " in r.split(b"\r\n", 1)[0]
        r = raw(
            
                b"GET http://[ HTTP/1.1\r\n"
                + f"Host: 127.0.0.1:{port}\r\n".encode()
                + f"Authorization: Bearer {server.token}\r\n".encode()
                + b"Connection: close\r\n\r\n"
            
        )
        assert b" 400 " in r.split(b"\r\n", 1)[0]
    finally:
        server.stop()


def test_server_init_failure_releases_lock_and_stop_without_serving_does_not_deadlock(tmp_path: Path):
    home = tmp_path / "home"
    store = RunnerStore(home)
    store.state_path.write_text("{corrupt")
    with pytest.raises(RunnerError):
        RunnerServer(store, port=0)
    # After fixing state, the same home can be acquired (no leaked flock/supervisor).
    store.state_path.unlink()
    server = RunnerServer(store, port=0)
    # Never called start_background/serve_forever; stop must still return promptly.
    t0 = time.monotonic()
    server.stop()
    assert time.monotonic() - t0 < 2.0
    server2 = RunnerServer(store, port=0)
    server2.stop()


def test_patch_name_does_not_restart_but_url_or_token_change_does(tmp_path: Path):
    source = tmp_path / "market"
    _market_source(source, env=["DEMO_TOKEN"])
    _, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            client.post("/api/marketplaces", json={"name": "demo", "source": str(source)})
            client.post("/api/plugins/demo-ext/install", json={"trust": True})
            r = client.post(
                "/api/instances",
                json={
                    "name": "Patch Me",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "patch-ext",
                    "token": "chv_patch_token_1",
                    "env": {"DEMO_TOKEN": "secret1"},
                    "start": True,
                },
            )
            iid = r.json()["id"]

            def pid():
                data = client.get(f"/api/instances/{iid}").json()
                return data["runtime"]["pid"] if data["runtime"]["status"] == "running" else None

            p1 = _wait(pid)
            r = client.patch(f"/api/instances/{iid}", json={"name": "Renamed"})
            assert r.status_code == 200
            assert r.json()["name"] == "Renamed"
            assert pid() == p1
            r = client.patch(f"/api/instances/{iid}", json={"token": "chv_patch_token_2"})
            assert r.status_code == 200
            p2 = _wait(lambda: (lambda x: x if x and x != p1 else None)(pid()))
            assert p2 != p1
            r = client.patch(
                f"/api/instances/{iid}", json={"chavanni_url": "http://127.0.0.1:9999"}
            )
            assert r.status_code == 200
            _wait(lambda: (lambda x: x if x and x != p2 else None)(pid()))
            client.post(f"/api/instances/{iid}/stop")
    finally:
        server.stop()


def test_local_ui_shell_has_nonce_csp_no_token_and_host_guard(tmp_path: Path):
    import re

    _, server = _start_server(tmp_path)
    try:
        with httpx.Client(base_url=server.base_url, timeout=5.0) as client:
            r = client.get("/")
            assert r.status_code == 200
            assert "text/html" in r.headers["content-type"]
            csp = r.headers["content-security-policy"]
            match = re.search(r"script-src 'nonce-([^']+)'", csp)
            assert match and "frame-ancestors 'none'" in csp and "default-src 'none'" in csp
            assert '__NONCE__' not in r.text and match.group(1) in r.text
            assert server.token not in r.text
            assert "Chavanni Runner" in r.text and "Add extension" in r.text
            assert "Paste connection setup from Chavanni" in r.text and "Extensions" in r.text
            assert "Set up extension" in r.text and "I trust " in r.text
            assert "Connection details received from Chavanni" in r.text
            assert "replace connection setup" not in r.text.lower() or "Replace connection setup" in r.text
            assert "clear-setup" in r.text and "flashButton" in r.text
            assert "aria-current" in r.text and "wizard-step" in r.text
            assert "style=" not in r.text and "[hidden]" in r.text
            for css_class in (
                "nav-item",
                "login-card",
                "plugin-option",
                "step-title",
                "manifest-box",
                "empty-state",
                "edit-card",
            ):
                assert "." + css_class in r.text
            assert "Run arguments" in r.text or "Run arguments for" in r.text
            assert "data-run-args-id" in r.text and "state.runArgs" in r.text
            assert "inst.env_set" in r.text and "inst.manifest_toml" in r.text
            assert "esc(d.token)" not in r.text and "esc(draft.token)" not in r.text
            assert "state.wizard" in r.text and "state.editingId !== null" in r.text
            assert "localStorage" not in r.text
            assert "<script src" not in r.text and "<link" not in r.text
            assert "@import" not in r.text and "url(http" not in r.text
            assert "onclick=" not in r.text and "onchange=" not in r.text
            assert 'activeEl.tagName' in r.text and 'state.busy || state.wizard' in r.text
            bad = client.get("/", headers={"Host": "evil.test"})
            assert bad.status_code == 400
            assert server.token not in bad.text
    finally:
        server.stop()


def test_tool_arguments_from_api_and_cli(tmp_path: Path, capsys):
    source = tmp_path / "tool-args-market"
    _market_source(
        source,
        mode="tool",
        script=(
            "import json, os, sys, time\n"
            "if 'wait' in sys.argv[1:]: time.sleep(0.8)\n"
            "print(json.dumps(sys.argv[1:]), flush=True)\n"
            "if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):\n"
            "    print('FILE=' + open(sys.argv[1], encoding='utf-8').read().strip(), flush=True)\n"
        ),
    )
    _, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            assert client.post(
                "/api/marketplaces", json={"name": "args", "source": str(source)}
            ).status_code == 201
            assert client.post(
                "/api/plugins/demo-ext/install", json={"trust": True}
            ).status_code == 200
            tool_dir = tmp_path / "work"
            tool_dir.mkdir()
            (tool_dir / "input.txt").write_text("hello-from-workdir\n", encoding="utf-8")
            (tool_dir / "plugin.py").write_text(
                "print('HIJACKED plugin.py from workdir', flush=True)\n", encoding="utf-8"
            )
            base_instance = {
                "name": "Arg Tool",
                "plugin_id": "demo-ext",
                "chavanni_url": "http://127.0.0.1:8765",
                "extension_id": "arg-ext",
                "token": "chv_arg_token",
            }
            bad_dir = client.post(
                "/api/instances", json={**base_instance, "workdir": "relative/path"}
            )
            assert bad_dir.status_code == 400
            missing_dir = client.post(
                "/api/instances", json={**base_instance, "workdir": str(tool_dir / "nope")}
            )
            assert missing_dir.status_code == 400
            r = client.post("/api/instances", json={**base_instance, "workdir": str(tool_dir)})
            assert r.status_code == 201, r.text
            assert r.json()["workdir"] == str(tool_dir.resolve())
            iid = r.json()["id"]

            def logs_contain(expected: str) -> bool:
                text = client.get(f"/api/instances/{iid}/logs?lines=500").json()["text"]
                return expected in text

            # Concurrent tool start is rejected instead of silently discarding arguments.
            r = client.post(f"/api/instances/{iid}/start", json={"arguments": ["input.txt", "wait"]})
            assert r.status_code == 200, r.text
            r = client.post(f"/api/instances/{iid}/start", json={"arguments": ["other"]})
            assert r.status_code == 400 and "already running" in r.json()["error"].lower()
            _wait(
                lambda: client.get(f"/api/instances/{iid}").json()["runtime"]["status"]
                == "exited"
            )
            assert _wait(lambda: logs_contain("FILE=hello-from-workdir"))
            assert "HIJACKED" not in client.get(f"/api/instances/{iid}/logs?lines=500").json()["text"]

            # Clearing workdir returns to default home; set it again for relative file args.
            r = client.patch(f"/api/instances/{iid}", json={"workdir": ""})
            assert r.status_code == 200 and r.json()["workdir"] is None
            r = client.patch(f"/api/instances/{iid}", json={"workdir": str(tool_dir)})
            assert r.status_code == 200 and r.json()["workdir"] == str(tool_dir.resolve())

            def run(arguments):
                r = client.post(
                    f"/api/instances/{iid}/start", json={"arguments": arguments}
                )
                assert r.status_code == 200, r.text
                _wait(
                    lambda: client.get(f"/api/instances/{iid}").json()["runtime"]["status"]
                    == "exited"
                )

            run('one "two words" \'three\'')
            assert _wait(lambda: logs_contain('["one", "two words", "three"]'))
            run(["a", "b c"])
            assert _wait(lambda: logs_contain('["a", "b c"]'))
            for bad in ("unterminated '", 5, ["x"] * 65, ["bad\x00arg"]):
                r = client.post(
                    f"/api/instances/{iid}/start", json={"arguments": bad}
                )
                assert r.status_code == 400, (bad, r.text)

            base_args = ["--home", str(server.store.home), "--port", str(server.port)]
            assert cli.main(
                [*base_args, "instance", "start", iid, "--arg", "cli one", "--arg", "cli-two"]
            ) == 0
            capsys.readouterr()
            _wait(
                lambda: (
                    client.get(f"/api/instances/{iid}").json()["runtime"]["status"]
                    == "exited"
                )
            )
            assert _wait(lambda: logs_contain('["cli one", "cli-two"]'))
    finally:
        server.stop()


def test_tool_missing_snapshot_script_is_rejected(tmp_path: Path):
    source = tmp_path / "missing-script-market"
    _market_source(source, mode="tool")
    meta_path = source / "extensions" / "demo" / "runner.json"
    meta = json.loads(meta_path.read_text())
    meta["command"] = ["python3", "missing.py"]
    meta_path.write_text(json.dumps(meta))
    _, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            assert client.post(
                "/api/marketplaces", json={"name": "missing", "source": str(source)}
            ).status_code == 201
            assert client.post(
                "/api/plugins/demo-ext/install", json={"trust": True}
            ).status_code == 200
            r = client.post(
                "/api/instances",
                json={
                    "name": "Missing Script",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "missing-ext",
                    "token": "chv_missing_token",
                },
            )
            iid = r.json()["id"]
            r = client.post(f"/api/instances/{iid}/start", json={})
            assert r.status_code == 400 and "missing snapshot" in r.json()["error"].lower()
    finally:
        server.stop()


def test_tool_command_script_paths_stay_in_snapshot(tmp_path: Path):
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    (snapshot / "tool.py").write_text("print('ok')\n")
    base = {"mode": "tool", "command": ["python3", "tool.py"]}
    resolved_cmd, _ = Supervisor._build_command(None, base, snapshot)
    assert resolved_cmd == [sys.executable, str((snapshot / "tool.py").resolve())]
    worker = snapshot / "worker"
    worker.write_text("print('worker')\n")
    resolved_worker, _ = Supervisor._build_command(
        None, {"mode": "tool", "command": ["python3", "worker"]}, snapshot
    )
    assert resolved_worker == [sys.executable, str(worker.resolve())]
    bash_worker, _ = Supervisor._build_command(
        None, {"mode": "tool", "command": ["bash", "-e", "worker"]}, snapshot
    )
    assert bash_worker == ["bash", "-e", str(worker.resolve())]
    python_flag, _ = Supervisor._build_command(
        None, {"mode": "tool", "command": ["python3", "-u", "worker"]}, snapshot
    )
    assert python_flag == [sys.executable, "-u", str(worker.resolve())]
    args_cmd, _ = Supervisor._build_command(
        None,
        {
            "mode": "tool",
            "command": ["mytool", "--endpoint", "https://example.com/api", "sub/arg"],
        },
        snapshot,
    )
    assert args_cmd == ["mytool", "--endpoint", "https://example.com/api", "sub/arg"]
    for command in (
        ["python3", "missing.py"],
        ["python3", "missing-worker"],
        ["python3", "../plugin.py"],
        ["python3", "/tmp/plugin.py"],
        ["python3", "sub\\plugin.py"],
        ["python3", "-m", "package", "subcommand"],
        ["python3", "-c", "print(1)"],
        ["ruby", "-e", "puts 1"],
        ["bash", "-c", "echo hi"],
        ["python3", "-Z", "worker"],
        ["python3", "-W", "ignore", "worker"],
        ["node", "--require", "./bootstrap.js", "worker.js"],
        ["python3"],
    ):
        with pytest.raises(RunnerError):
            Supervisor._build_command(None, {"mode": "tool", "command": command}, snapshot)


def test_daemon_official_background_refresh_and_offline_start(tmp_path: Path, monkeypatch):
    from chavanni_runner import config as runner_config

    source = tmp_path / "official-market"
    _market_source(source, mode="tool")
    monkeypatch.setenv(runner_config.ENV_OFFICIAL_MARKETPLACE_URL, str(source))
    monkeypatch.setenv(runner_config.ENV_TRUST_OFFICIAL_MARKETPLACE, "1")
    server = RunnerServer(
        RunnerStore(tmp_path / "home"),
        port=0,
        auto_refresh_official=True,
        supervisor_options={"restart_base": 0.05, "restart_max": 0.2, "max_restarts": 2},
    )
    server.start_background()
    try:
        with _client(server) as client:
            def ready():
                item = client.get("/api/marketplaces").json()["marketplaces"][0]
                return item if item["status"] == "ready" else None

            official = _wait(ready, timeout=8.0)
            assert official["official"] and official["trusted"] and official["plugin_count"] == 1
            plugins = client.get("/api/plugins").json()["available"]
            assert plugins[0]["id"] == "demo-ext" and plugins[0]["official"] and plugins[0]["trusted"]
            assert client.post("/api/plugins/demo-ext/install", json={}).status_code == 200
    finally:
        server.stop()

    # A failed initial official fetch must not stop the daemon serving local state.
    monkeypatch.setenv(
        runner_config.ENV_OFFICIAL_MARKETPLACE_URL, str(tmp_path / "missing-official")
    )
    server2 = RunnerServer(
        RunnerStore(tmp_path / "home-offline"),
        port=0,
        auto_refresh_official=True,
        supervisor_options={"restart_base": 0.05, "restart_max": 0.2, "max_restarts": 2},
    )
    server2.start_background()
    try:
        with _client(server2) as client:
            assert client.get("/api/health").status_code == 200

            def failed():
                item = client.get("/api/marketplaces").json()["marketplaces"][0]
                return item if item["status"] == "error" else None

            official = _wait(failed, timeout=8.0)
            assert official["error"] and official["plugin_count"] == 0
            assert client.get("/api/plugins").json()["available"] == []
            assert client.post("/api/marketplaces/demo/update", json={}).status_code in (400, 404)
    finally:
        server2.stop()


def test_tool_upgrade_runs_new_snapshot_executable_behavior(tmp_path: Path):
    source = tmp_path / "upgrade-market"
    _market_source(
        source,
        mode="tool",
        script="print('VERSION-ONE', flush=True)\n",
    )
    _, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            assert client.post(
                "/api/marketplaces", json={"name": "upgrade", "source": str(source)}
            ).status_code == 201
            assert client.post(
                "/api/plugins/demo-ext/install", json={"trust": True}
            ).status_code == 200
            r = client.post(
                "/api/instances",
                json={
                    "name": "Upgrade Tool",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "upgrade-ext",
                    "token": "chv_upgrade_token",
                },
            )
            iid = r.json()["id"]
            assert client.post(f"/api/instances/{iid}/start", json={}).status_code == 200
            _wait(
                lambda: client.get(f"/api/instances/{iid}").json()["runtime"]["status"]
                == "exited"
            )
            assert "VERSION-ONE" in client.get(f"/api/instances/{iid}/logs").json()["text"]

            plugin = source / "extensions" / "demo"
            (plugin / "plugin.py").write_text("print('VERSION-TWO', flush=True)\n")
            (plugin / "chavanni-extension.toml").write_text(
                'id = "demo-ext"\nversion = "0.2.0"\ncontract = "chavanni/1"\n'
            )
            idx = json.loads((source / "chavanni-marketplace.json").read_text())
            idx["plugins"][0]["version"] = "0.2.0"
            (source / "chavanni-marketplace.json").write_text(json.dumps(idx))
            assert client.post("/api/marketplaces/upgrade/update", json={}).status_code == 200
            assert client.post(
                "/api/plugins/demo-ext/upgrade", json={"trust": True}
            ).status_code == 200
            assert client.post(f"/api/instances/{iid}/start", json={}).status_code == 200
            _wait(
                lambda: client.get(f"/api/instances/{iid}").json()["runtime"]["status"]
                == "exited"
            )
            text = client.get(f"/api/instances/{iid}/logs").json()["text"]
            assert "VERSION-TWO" in text
            history = client.get("/api/plugins/demo-ext/history").json()["history"]
            assert [item["version"] for item in history] == ["0.2.0", "0.1.0"]
            assert [item["is_active"] for item in history] == [True, False]
            rolled = client.post("/api/plugins/demo-ext/rollback", json={})
            assert rolled.status_code == 200
            assert rolled.json()["plugin"]["version"] == "0.1.0"
            assert client.post(f"/api/instances/{iid}/start", json={}).status_code == 200
            _wait(
                lambda: client.get(f"/api/instances/{iid}").json()["runtime"]["status"]
                == "exited"
            )
            assert "VERSION-ONE" in client.get(f"/api/instances/{iid}/logs").json()["text"]
    finally:
        server.stop()


def test_python_plugin_uses_runner_interpreter_even_without_path(tmp_path: Path, monkeypatch):
    source = tmp_path / "interp-market"
    _market_source(
        source,
        mode="tool",
        script="import sys; print('PYEXE=' + sys.executable, flush=True)\n",
    )
    _, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            assert client.post(
                "/api/marketplaces", json={"name": "interp", "source": str(source)}
            ).status_code == 201
            assert client.post(
                "/api/plugins/demo-ext/install", json={"trust": True}
            ).status_code == 200
            r = client.post(
                "/api/instances",
                json={
                    "name": "Interpreter",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "interp-ext",
                    "token": "chv_interp_token",
                },
            )
            iid = r.json()["id"]
            monkeypatch.setenv("PATH", "/nonexistent-bin")
            assert client.post(f"/api/instances/{iid}/start", json={}).status_code == 200
            _wait(
                lambda: client.get(f"/api/instances/{iid}").json()["runtime"]["status"]
                == "exited"
            )
            logs = client.get(f"/api/instances/{iid}/logs").json()["text"]
            assert f"PYEXE={sys.executable}" in logs
    finally:
        server.stop()


def test_legacy_bundled_command_gives_actionable_upgrade_error(tmp_path: Path):
    source = tmp_path / "legacy-market"
    _market_source(source, mode="service")
    meta = json.loads((source / "extensions" / "demo" / "runner.json").read_text())
    meta["command"] = ["missing-legacy-chavanni-mail", "--listen"]
    (source / "extensions" / "demo" / "runner.json").write_text(json.dumps(meta))
    store, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            assert client.post(
                "/api/marketplaces", json={"name": "legacy", "source": str(source)}
            ).status_code == 201
            assert client.post(
                "/api/plugins/demo-ext/install", json={"trust": True}
            ).status_code == 200
            with store.transaction() as state:
                rec = state["plugins"]["demo-ext"]["active"]
                rec["bundled"] = True
                rec["marketplace"] = "bundled"
                rec.pop("official", None)
                rec.pop("trusted", None)
            r = client.post(
                "/api/instances",
                json={
                    "name": "Legacy",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "legacy-ext",
                    "token": "chv_legacy_token",
                },
            )
            iid = r.json()["id"]
            r = client.post(f"/api/instances/{iid}/start", json={})
            assert r.status_code == 400
            message = r.json()["error"].lower()
            assert "old bundled marketplace" in message and "upgrade" in message
    finally:
        server.stop()


def test_stop_cancels_inflight_official_git_clone_and_cleans_staging(tmp_path: Path, monkeypatch):
    marker = tmp_path / "git-started"
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    git = bin_dir / "git"
    git.write_text(f"#!/bin/sh\ntouch '{marker}'\nsleep 30\n")
    git.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ.get('PATH', '')}")
    monkeypatch.setenv(
        "CHAVANNI_RUNNER_OFFICIAL_MARKETPLACE_URL",
        "https://example.test/example/market.git",
    )
    monkeypatch.setenv("CHAVANNI_RUNNER_TRUST_OFFICIAL_MARKETPLACE", "1")
    store = RunnerStore(tmp_path / "home")
    server = RunnerServer(
        store,
        port=0,
        auto_refresh_official=True,
        supervisor_options={"restart_base": 0.05, "restart_max": 0.2, "max_restarts": 2},
    )
    thread = server._official_thread
    assert thread is not None
    _wait(lambda: marker.exists(), timeout=8.0, interval=0.02)
    assert thread.is_alive()
    started = time.monotonic()
    server.stop()
    assert time.monotonic() - started < 4.0
    assert not thread.is_alive()
    leftovers = list((store.home / "marketplaces").glob(".official-*"))
    assert leftovers == []


def test_runner_ui_reuses_chavanni_design_tokens():
    from chavanni_runner.ui import UI_HTML

    theme = (Path(__file__).resolve().parents[2] / "frontend/src/styles/theme.css").read_text()
    for token, value in (
        ("--cv-surface", "#f3ead8"),
        ("--cv-rail", "#efe4cf"),
        ("--cv-surface-raised", "#f8f2e4"),
        ("--cv-ink", "#1b2748"),
        ("--cv-rule", "#d3c3a5"),
        ("--cv-accent", "#a83424"),
        ("--cv-gain", "#1f5d43"),
    ):
        assert f"{token}: {value}" in theme
        assert f"{token}: {value}" in UI_HTML
    for text in (
        '"Inter", system-ui',
        '"Source Serif 4", "Iowan Old Style", Georgia, serif',
        '"IBM Plex Mono", ui-monospace',
        "--cv-radius: 2px",
    ):
        assert text in UI_HTML
    assert "box-shadow" not in UI_HTML.split("</style>", 1)[0]
    assert "@import" not in UI_HTML
    for marker in (
        "history: (inst && inst.history) || []",
        'data-action="rollback-plugin"',
        "renderPluginHistory",
        "activation_status",
        "activation_error",
        "Snapshots & rollback",
        "data-history-id",
        "historyOpen",
        "toggle",
        "data-action=\"check-activate-plugin\"",
        "data-action=\"copy-pending-manifest\"",
        "renderPendingUpdate",
        "compatibility unverified",
    ):
        assert marker in UI_HTML


def test_service_update_restart_failure_preserves_snapshots_rollback_and_cli_preview(tmp_path: Path, capsys):
    source = tmp_path / "fail-market"
    _market_source(
        source,
        mode="service",
        script="import time\nprint('SERVICE-ONE', flush=True)\ntime.sleep(60)\n",
    )
    store, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            assert client.post(
                "/api/marketplaces", json={"name": "fail", "source": str(source)}
            ).status_code == 201
            assert client.post(
                "/api/plugins/demo-ext/install", json={"trust": True}
            ).status_code == 200
            r = client.post(
                "/api/instances",
                json={
                    "name": "Restart Fail",
                    "plugin_id": "demo-ext",
                    "chavanni_url": "http://127.0.0.1:8765",
                    "extension_id": "restart-ext",
                    "token": "chv_restart_token",
                },
            )
            iid = r.json()["id"]
            assert client.post(f"/api/instances/{iid}/start", json={}).status_code == 200
            _wait(
                lambda: client.get(f"/api/instances/{iid}").json()["runtime"]["status"]
                == "running"
            )
            plugin = source / "extensions" / "demo"
            (plugin / "plugin.py").write_text("print('SERVICE-TWO', flush=True)\n")
            (plugin / "chavanni-extension.toml").write_text(
                'id = "demo-ext"\nversion = "0.2.0"\ncontract = "chavanni/1"\n'
            )
            meta = json.loads((plugin / "runner.json").read_text())
            meta["command"] = ["definitely-missing-runner-command", "--listen"]
            meta["timeout"] = 30
            (plugin / "runner.json").write_text(json.dumps(meta))
            idx = json.loads((source / "chavanni-marketplace.json").read_text())
            idx["plugins"][0]["version"] = "0.2.0"
            (source / "chavanni-marketplace.json").write_text(json.dumps(idx))
            assert client.post("/api/marketplaces/fail/update", json={}).status_code == 200
            preview = client.get("/api/plugins/demo-ext/preview?marketplace=fail").json()
            assert preview["version_changed"] is True
            assert preview["runner"]["diff"]["command"]["to"][0] == "definitely-missing-runner-command"
            assert preview["runner"]["diff"]["other_changed"] == ["timeout"]
            assert preview["restart_required"] is True
            assert preview["affected_instances"] == [iid]
            assert client.get("/api/plugins/demo-ext/history").json()["history"][0]["is_active"] is True
            failed = client.post(
                "/api/plugins/demo-ext/upgrade", json={"trust": True}
            )
            assert failed.status_code == 200
            payload = failed.json()
            assert payload["restart_errors"], payload
            assert payload["plugin"]["version"] == "0.2.0"
            assert payload["plugin"]["activation_status"] == "failed"
            bundle = store.load()["plugins"]["demo-ext"]
            assert [item["version"] for item in bundle["history"]] == ["0.1.0"]
            assert (store.home / bundle["history"][0]["path"]).is_dir()
            assert (store.home / bundle["active"]["path"]).is_dir()
            history = client.get("/api/plugins/demo-ext/history").json()["history"]
            assert history[0]["activation_status"] == "failed"
            # Re-requesting the same failed snapshot is a no-op and must not clear failure status.
            noop = client.post("/api/plugins/demo-ext/upgrade", json={"trust": True})
            assert noop.status_code == 200
            assert noop.json()["changed"] is False
            assert noop.json()["plugin"]["activation_status"] == "failed"
            assert len(store.load()["plugins"]["demo-ext"]["history"]) == 1
            rolled = client.post("/api/plugins/demo-ext/rollback", json={})
            assert rolled.status_code == 200
            rolled_data = rolled.json()
            assert rolled_data["plugin"]["version"] == "0.1.0"
            assert not rolled_data["restart_errors"]
            assert iid in rolled_data["restarted"]
            active = store.load()["plugins"]["demo-ext"]["active"]
            assert active["version"] == "0.1.0" and active["activation_status"] == "ok"
            assert len(store.load()["plugins"]["demo-ext"]["history"]) == 1
            assert (store.home / store.load()["plugins"]["demo-ext"]["history"][0]["path"]).is_dir()

            base_args = ["--home", str(store.home), "--port", str(server.port)]
            capsys.readouterr()
            assert cli.main(
                [*base_args, "plugin", "upgrade", "demo-ext", "--dry-run", "--marketplace", "fail"]
            ) == 0
            out = capsys.readouterr().out
            assert "v0.1.0" in out and "v0.2.0" in out
            assert "definitely-missing-runner-command" in out
            assert "timeout" in out
            assert "--dry-run" not in out
            assert store.load()["plugins"]["demo-ext"]["active"]["version"] == "0.1.0"
            assert cli.main([*base_args, "plugin", "history", "demo-ext"]) == 0
            out = capsys.readouterr().out
            assert "active" in out and "previous" in out and "0.2.0" in out
            assert "error:" in out
    finally:
        server.stop()


def test_api_preview_confirmation_binds_digest_and_marketplace_identity(tmp_path: Path):
    source = tmp_path / "bind-market"
    _market_source(source, mode="tool", script="print('V1', flush=True)\n")
    _, server = _start_server(tmp_path)
    try:
        with _client(server) as client:
            assert client.post(
                "/api/marketplaces", json={"name": "bind", "source": str(source)}
            ).status_code == 201
            assert client.post(
                "/api/plugins/demo-ext/install", json={"trust": True}
            ).status_code == 200
            plugin = source / "extensions" / "demo"
            (plugin / "plugin.py").write_text("print('V2', flush=True)\n")
            (plugin / "chavanni-extension.toml").write_text(
                'id = "demo-ext"\nversion = "0.2.0"\ncontract = "chavanni/1"\n'
            )
            idx = json.loads((source / "chavanni-marketplace.json").read_text())
            idx["plugins"][0]["version"] = "0.2.0"
            (source / "chavanni-marketplace.json").write_text(json.dumps(idx))
            assert client.post("/api/marketplaces/bind/update", json={}).status_code == 200
            preview = client.get("/api/plugins/demo-ext/preview?marketplace=bind").json()
            target = preview["target"]
            # Marketplace changes again after the preview was shown.
            (plugin / "plugin.py").write_text("print('V3', flush=True)\n")
            (plugin / "chavanni-extension.toml").write_text(
                'id = "demo-ext"\nversion = "0.3.0"\ncontract = "chavanni/1"\n'
            )
            idx["plugins"][0]["version"] = "0.3.0"
            (source / "chavanni-marketplace.json").write_text(json.dumps(idx))
            assert client.post("/api/marketplaces/bind/update", json={}).status_code == 200
            stale_body = {
                "trust": True,
                "upgrade": True,
                "expected_digest": target["digest"],
                "expected_marketplace": target["marketplace"],
                "expected_source": target["marketplace_source"],
                "expected_official": target["official"],
                "expected_trusted": target["trusted"],
            }
            stale = client.post("/api/plugins/demo-ext/upgrade", json=stale_body)
            assert stale.status_code == 400
            assert "changed since the preview" in stale.json()["error"].lower()
            assert client.get("/api/plugins").json()["installed"][0]["version"] == "0.1.0"
            fresh = client.get("/api/plugins/demo-ext/preview?marketplace=bind").json()
            fresh_target = fresh["target"]
            current = fresh.get("current") or {}
            ok = client.post(
                "/api/plugins/demo-ext/upgrade",
                json={
                    "trust": True,
                    "upgrade": True,
                    "expected_digest": fresh_target["digest"],
                    "expected_marketplace": fresh_target["marketplace"],
                    "expected_source": fresh_target["marketplace_source"],
                    "expected_official": fresh_target["official"],
                    "expected_trusted": fresh_target["trusted"],
                    "expected_current_digest": current.get("digest") or "",
                    "expected_current_version": current.get("version") or "",
                    "expected_current_marketplace": current.get("marketplace") or "",
                    "expected_current_source": current.get("marketplace_source") or "",
                },
            )
            assert ok.status_code == 200
            assert ok.json()["plugin"]["version"] == "0.3.0"
    finally:
        server.stop()
