"""Local HTTP API for chavanni-runner (auth token required; loopback only)."""

from __future__ import annotations

import errno
import fcntl
import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from chavanni_runner import compatibility, instances
from chavanni_runner import marketplace as mkt
from chavanni_runner.store import RunnerError, RunnerStore
from chavanni_runner.supervisor import Supervisor
from chavanni_runner.ui import UI_HTML

RUNNER_VERSION = "0.1.0"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_BODY_BYTES = 256 * 1024


class _DaemonHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    daemon: RunnerServer


class RunnerServer:
    """Single-process runner daemon: supervisor + authenticated loopback HTTP API."""

    def __init__(
        self,
        store: RunnerStore,
        *,
        host: str = "127.0.0.1",
        port: int = 4310,
        acquire_lock: bool = True,
        supervisor_options: dict[str, Any] | None = None,
        auto_refresh_official: bool = True,
    ) -> None:
        if host not in LOOPBACK_HOSTS:
            raise RunnerError("Runner only binds to loopback (127.0.0.1 or localhost).")
        self.store = store
        self.host = "127.0.0.1"
        self._lock_fd: int | None = None
        self.supervisor: Supervisor | None = None
        self.thread: threading.Thread | None = None
        self._serving = False
        self.lifecycle_lock = threading.RLock()
        try:
            if acquire_lock:
                self._lock_fd = self._acquire_supervisor_lock(store)
            self.token = store.get_or_create_api_token()
            self.supervisor = Supervisor(store, **(supervisor_options or {}))
            self.supervisor.sync()
            official = mkt.ensure_official_marketplace(store)
            self.httpd = _DaemonHTTPServer((self.host, int(port)), _Handler)
            self.httpd.daemon = self
            self._official_cancel = threading.Event()
            self._official_thread: threading.Thread | None = None
            if auto_refresh_official and official.get("status") == "pending":
                self._official_thread = threading.Thread(
                    target=self._refresh_official_safe,
                    name="chavanni-runner-official-refresh",
                    daemon=True,
                )
                self._official_thread.start()
        except BaseException:
            if self.supervisor is not None:
                self.supervisor.close()
                self.supervisor = None
            self._release_lock()
            raise

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def auth_url(self) -> str:
        return f"{self.base_url}/#token={self.token}"

    def _refresh_official_safe(self) -> None:
        try:
            mkt.refresh_official_marketplace(
                self.store, cancel_event=self._official_cancel
            )
        except RunnerError:
            pass

    def _acquire_supervisor_lock(self, store: RunnerStore) -> int:
        path = store.home / "supervisor.lock"
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_RDWR | nofollow, 0o600)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise RunnerError("Runner lock file must not be a symbolic link.") from exc
            raise RunnerError(f"Could not open runner lock: {exc}") from exc
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            raise RunnerError(
                "Another chavanni-runner is already running for this runner home."
            ) from exc
        return fd

    def _release_lock(self) -> None:
        fd = self._lock_fd
        self._lock_fd = None
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(fd)

    def _serve_thread(self) -> None:
        try:
            self.httpd.serve_forever(poll_interval=0.1)
        finally:
            self._serving = False

    def start_background(self) -> None:
        if self.thread is not None:
            return
        self._serving = True
        self.thread = threading.Thread(
            target=self._serve_thread,
            name="chavanni-runner-http",
            daemon=True,
        )
        self.thread.start()

    def serve_forever(self) -> None:
        self._serving = True
        try:
            self.httpd.serve_forever(poll_interval=0.25)
        finally:
            self._serving = False

    def stop(self) -> None:
        cancel = getattr(self, "_official_cancel", None)
        if cancel is not None:
            cancel.set()
        official_thread = getattr(self, "_official_thread", None)
        if official_thread is not None:
            try:
                official_thread.join(timeout=5.0)
            except Exception:  # noqa: BLE001
                pass
            self._official_thread = None
        if self._serving:
            try:
                self.httpd.shutdown()
            except Exception:  # noqa: BLE001
                pass
        if self.thread is not None:
            try:
                self.thread.join(timeout=3.0)
            except Exception:  # noqa: BLE001
                pass
            self.thread = None
        try:
            self.httpd.server_close()
        finally:
            if self.supervisor is not None:
                self.supervisor.close()
                self.supervisor = None
            self._release_lock()


def _response_headers(handler: BaseHTTPRequestHandler, status: int, length: int) -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(length))
    handler.send_header("Connection", "close")
    handler.close_connection = True
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Pragma", "no-cache")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.send_header(
        "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
    )
    handler.end_headers()


class _Handler(BaseHTTPRequestHandler):
    server: _DaemonHTTPServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    @property
    def daemon(self) -> RunnerServer:
        return self.server.daemon

    def _send(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        _response_headers(self, status, len(body))
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _send_html(self, status: int, html_text: str, *, nonce: str) -> None:
        body = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.close_connection = True
        self.send_header("Cache-Control", "no-store")
        self.send_header("Pragma", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
            "connect-src 'self'; img-src 'self'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _check_host(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        port = self.daemon.port
        allowed = {
            f"127.0.0.1:{port}",
            f"localhost:{port}",
            f"[::1]:{port}",
        }
        if host not in allowed:
            self._send(400, {"error": "Host header must be a loopback address for this runner."})
            return False
        return True

    def _check_auth(self) -> bool:
        header = self.headers.get("Authorization") or ""
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        expected = self.daemon.token
        try:
            ok = bool(token) and hmac.compare_digest(
                token.encode("utf-8", "surrogateescape"),
                expected.encode("utf-8", "surrogateescape"),
            )
        except (UnicodeError, TypeError):
            ok = False
        if not ok:
            self._send(401, {"error": "Runner API token required."})
            return False
        return True

    def _check_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        port = self.daemon.port
        allowed = {
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            f"http://[::1]:{port}",
        }
        if origin.strip().lower() not in allowed:
            self._send(403, {"error": "Cross-origin runner requests are not allowed."})
            return False
        return True

    def _bool_body(self, body: dict[str, Any], key: str, default: bool = False) -> bool:
        if key not in body or body[key] is None:
            return default
        value = body[key]
        if not isinstance(value, bool):
            raise RunnerError(f"{key} must be true or false.")
        return value

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError as exc:
            raise RunnerError("Invalid Content-Length.") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise RunnerError("Request body is too large.")
        if length == 0:
            return {}
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            raise RunnerError("Mutations require Content-Type: application/json.")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise RunnerError("Request body is not valid JSON.") from exc
        if not isinstance(data, dict):
            raise RunnerError("Request body must be a JSON object.")
        return data

    def _dispatch(self, method: str) -> None:
        try:
            if not self._check_host():
                return
            split = urlsplit(self.path)
            if method == "GET" and split.path == "/":
                nonce = __import__("secrets").token_urlsafe(18)
                self._send_html(200, UI_HTML.replace("__NONCE__", nonce), nonce=nonce)
                return
            if not self._check_auth():
                return
            if method in ("POST", "PATCH", "PUT", "DELETE") and not self._check_origin():
                return
            raw_segments = [s for s in split.path.split("/") if s]
            segments = [unquote(s) for s in raw_segments]
            query = parse_qs(split.query, keep_blank_values=True)
            if len(segments) < 2 or segments[0] != "api":
                self._send(404, {"error": "Not found."})
                return
            resource = segments[1]
            if method == "GET" and resource == "health" and len(segments) == 2:
                self._send(200, {"ok": True, "version": RUNNER_VERSION})
                return
            if resource == "status" and method == "GET" and len(segments) == 2:
                self._send(200, self._status())
                return
            if resource == "instances":
                self._handle_instances(method, segments[2:], query)
                return
            if resource == "marketplaces":
                self._handle_marketplaces(method, segments[2:], query)
                return
            if resource == "plugins":
                self._handle_plugins(method, segments[2:], query)
                return
            self._send(404, {"error": "Not found."})
        except (RunnerError, ValueError) as exc:
            self._send(400, {"error": str(exc)})
        except Exception:  # noqa: BLE001 - never leak internals or secrets
            self._send(500, {"error": "Runner request failed."})

    def _status(self) -> dict[str, Any]:
        store = self.daemon.store
        supervisor = self.daemon.supervisor
        inst_list = instances.list_instances(store)
        states = supervisor.status_all()
        markets = mkt.list_marketplaces(store)
        plugins = mkt.list_plugins(store)
        running = sum(1 for s in states.values() if s.get("status") == "running")
        return {
            "version": RUNNER_VERSION,
            "instances": len(inst_list),
            "running": running,
            "marketplaces": len(markets),
            "plugins_available": len(plugins),
            "plugins_installed": len(mkt.installed_plugins(store)),
        }

    def _instance_detail(self, instance_id: str) -> dict[str, Any]:
        detail = instances.get_instance(self.daemon.store, instance_id)
        detail["runtime"] = self.daemon.supervisor.status(instance_id)
        return detail

    def _handle_instances(
        self, method: str, rest: list[str], query: dict[str, list[str]]
    ) -> None:
        store = self.daemon.store
        sup = self.daemon.supervisor
        if not rest:
            if method == "GET":
                items = []
                for item in instances.list_instances(store):
                    item["runtime"] = sup.status(item["id"])
                    items.append(item)
                self._send(200, {"instances": items})
                return
            if method == "POST":
                body = self._read_json()
                start = self._bool_body(body, "start")
                with self.daemon.lifecycle_lock:
                    rec = instances.add_instance(
                        store,
                        name=str(body.get("name") or ""),
                        plugin_id=str(body.get("plugin_id") or ""),
                        chavanni_url=str(body.get("chavanni_url") or ""),
                        extension_id=str(body.get("extension_id") or ""),
                        token=str(body.get("token") or ""),
                        env=body.get("env"),
                        workdir=body.get("workdir"),
                    )
                    sup.sync()
                    if start:
                        sup.start(rec["id"])
                self._send(201, self._instance_detail(rec["id"]))
                return
            self._send(405, {"error": "Method not allowed."})
            return
        iid = rest[0]
        if len(rest) == 1:
            if method == "GET":
                self._send(200, self._instance_detail(iid))
                return
            if method == "PATCH":
                body = self._read_json()
                with self.daemon.lifecycle_lock:
                    was_active = sup.status(iid).get("status") in (
                        "running",
                        "backoff",
                        "crash_loop",
                    )
                    detail_before = instances.get_instance(store, iid)
                    secrets_before = instances.instance_secrets(store, iid)
                    instances.update_instance(
                        store,
                        iid,
                        name=body.get("name"),
                        chavanni_url=body.get("chavanni_url"),
                        extension_id=body.get("extension_id"),
                        token=body.get("token"),
                        env=body.get("env"),
                        workdir=(
                            body["workdir"] if "workdir" in body else instances.UNSET
                        ),
                    )
                    detail_after = instances.get_instance(store, iid)
                    secrets_after = instances.instance_secrets(store, iid)
                    restart_needed = (
                        detail_before.get("chavanni_url") != detail_after.get("chavanni_url")
                        or detail_before.get("extension_id") != detail_after.get("extension_id")
                        or secrets_before.get("token") != secrets_after.get("token")
                        or secrets_before.get("env") != secrets_after.get("env")
                        or detail_before.get("workdir") != detail_after.get("workdir")
                    )
                    sup.sync()
                    if (
                        was_active
                        and restart_needed
                        and detail_before.get("plugin_mode") == "service"
                    ):
                        sup.restart(iid)
                self._send(200, self._instance_detail(iid))
                return
            if method == "DELETE":
                with self.daemon.lifecycle_lock:
                    inst = instances.get_instance(store, iid)
                    try:
                        sup.stop(iid, persist=False)
                    except RunnerError:
                        pass
                    instances.remove_instance(store, iid)
                    sup.sync()
                self._send(200, {"ok": True, "id": inst["id"]})
                return
            self._send(405, {"error": "Method not allowed."})
            return
        action = rest[1]
        if len(rest) == 2 and method == "POST" and action in ("start", "stop", "restart"):
            body = self._read_json() if action == "start" else {}
            with self.daemon.lifecycle_lock:
                if action == "start":
                    sup.start(iid, arguments=body.get("arguments"))
                elif action == "stop":
                    sup.stop(iid)
                else:
                    sup.restart(iid)
                sup.sync()
            self._send(200, self._instance_detail(iid))
            return
        if len(rest) == 2 and method == "GET" and action == "logs":
            try:
                lines = int((query.get("lines") or ["200"])[0])
            except ValueError as exc:
                raise RunnerError("lines must be an integer.") from exc
            text = sup.logs(iid, lines=lines)
            self._send(
                200,
                {"id": iid, "lines": lines, "text": text},
            )
            return
        self._send(404, {"error": "Not found."})

    def _handle_marketplaces(
        self, method: str, rest: list[str], query: dict[str, list[str]]
    ) -> None:
        store = self.daemon.store
        if not rest:
            if method == "GET":
                self._send(200, {"marketplaces": mkt.list_marketplaces(store)})
                return
            if method == "POST":
                body = self._read_json()
                rec = mkt.add_marketplace(
                    store, str(body.get("name") or ""), str(body.get("source") or "")
                )
                self._send(201, {"marketplace": rec})
                return
            self._send(405, {"error": "Method not allowed."})
            return
        name = rest[0]
        if len(rest) == 1 and method == "DELETE":
            mkt.remove_marketplace(store, name)
            self._send(200, {"ok": True, "name": name})
            return
        if len(rest) == 2 and rest[1] == "update" and method == "POST":
            rec = mkt.update_marketplace(store, name)
            self._send(200, {"marketplace": rec})
            return
        self._send(404, {"error": "Not found."})

    def _restart_plugin_services(self, plugin_id: str) -> tuple[list[str], list[dict[str, str]]]:
        store = self.daemon.store
        sup = self.daemon.supervisor
        restarted: list[str] = []
        errors: list[dict[str, str]] = []
        with self.daemon.lifecycle_lock:
            for inst in instances.list_instances(store):
                if inst.get("plugin_id") != plugin_id or inst.get("plugin_mode") != "service":
                    continue
                try:
                    if sup.status(inst["id"]).get("desired_state") == "running":
                        sup.restart(inst["id"])
                        restarted.append(inst["id"])
                except RunnerError as exc:
                    errors.append({"id": inst["id"], "error": str(exc)})
        return restarted, errors

    def _handle_plugins(
        self, method: str, rest: list[str], query: dict[str, list[str]]
    ) -> None:
        store = self.daemon.store
        if not rest and method == "GET":
            installed = []
            for rec in mkt.installed_plugins(store):
                item = {
                    k: v
                    for k, v in rec.items()
                    if k not in ("path", "absolute_path")
                }
                item["manifest_toml"] = instances.plugin_manifest_toml(store, rec)
                history = [
                    {
                        k: v
                        for k, v in entry.items()
                        if k not in ("path", "absolute_path")
                    }
                    for entry in mkt.plugin_history(store, rec["id"])
                    if not entry.get("is_active")
                ]
                item["history"] = history
                item["pending_update"] = mkt.get_pending_update(store, rec["id"])
                installed.append(item)
            self._send(200, {"available": mkt.list_plugins(store), "installed": installed})
            return
        if len(rest) == 1 and method == "DELETE":
            mkt.uninstall_plugin(store, rest[0])
            self._send(200, {"ok": True, "id": rest[0]})
            return
        if len(rest) == 2 and method == "GET" and rest[1] == "history":
            entries = [
                {k: v for k, v in entry.items() if k not in ("path", "absolute_path")}
                for entry in mkt.plugin_history(store, rest[0])
            ]
            self._send(200, {"plugin_id": rest[0], "history": entries})
            return
        if len(rest) == 2 and method == "GET" and rest[1] == "preview":
            marketplace = (query.get("marketplace") or [None])[0]
            preview = mkt.plugin_update_preview(store, rest[0], marketplace=marketplace)
            try:
                info = mkt.plugin_update_target_info(
                    store, rest[0], marketplace=marketplace, upgrade=True
                )
                preview["compatibility"] = compatibility.preflight_update(store, info)
            except RunnerError as exc:
                preview["compatibility"] = {
                    "status": "blocked",
                    "errors": [str(exc)],
                    "warnings": [],
                    "missing_features": [],
                }
            self._send(200, preview)
            return
        if len(rest) == 2 and method == "POST" and rest[1] in ("install", "upgrade"):
            body = self._read_json()
            upgrade_flag = self._bool_body(body, "upgrade")
            trust = self._bool_body(body, "trust")
            upgrade = rest[1] == "upgrade" or upgrade_flag

            def opt_str(field: str, limit: int = 256) -> str | None:
                value = body.get(field)
                if value is None:
                    return None
                if not isinstance(value, str) or len(value) > limit:
                    raise RunnerError(f"{field} must be text.")
                return value

            def opt_bool(field: str) -> bool | None:
                if field not in body or body.get(field) is None:
                    return None
                value = body.get(field)
                if not isinstance(value, bool):
                    raise RunnerError(f"{field} must be true or false.")
                return value

            expected_digest = opt_str("expected_digest")
            expected_marketplace = opt_str("expected_marketplace")
            expected_source = opt_str("expected_source", 2000)
            expected_official = opt_bool("expected_official")
            expected_trusted = opt_bool("expected_trusted")
            expected_current_digest = opt_str("expected_current_digest")
            expected_current_version = opt_str("expected_current_version")
            expected_current_marketplace = opt_str("expected_current_marketplace")
            expected_current_source = opt_str("expected_current_source", 2000)
            with self.daemon.lifecycle_lock:
                if upgrade:
                    info = mkt.plugin_update_target_info(
                        store,
                        rest[0],
                        marketplace=body.get("marketplace"),
                        upgrade=True,
                        expected_digest=expected_digest,
                        expected_marketplace=expected_marketplace,
                        expected_source=expected_source,
                        expected_official=expected_official,
                        expected_trusted=expected_trusted,
                        expected_current_digest=expected_current_digest,
                        expected_current_version=expected_current_version,
                        expected_current_marketplace=expected_current_marketplace,
                        expected_current_source=expected_current_source,
                    )
                    target = info["target"]
                    if not target["trusted"] and not trust:
                        raise RunnerError(
                            f"Plugin '{rest[0]}' comes from untrusted marketplace "
                            f"'{target['marketplace']}' and executes third-party code. Confirm "
                            "trust (--trust / UI confirmation) to install."
                        )
                    if info["up_to_date"]:
                        mkt.clear_pending_update(store, rest[0])
                        public = {
                            k: v
                            for k, v in mkt.get_installed_plugin(store, rest[0]).items()
                            if k not in ("path", "absolute_path")
                        }
                        self._send(
                            200,
                            {
                                "plugin": public,
                                "changed": False,
                                "staged": None,
                                "restarted": [],
                                "restart_errors": [],
                            },
                        )
                        return
                    report = compatibility.preflight_update(store, info)
                    if report["status"] == "blocked":
                        raise RunnerError(
                            report["errors"][0]
                            if report["errors"]
                            else "Plugin compatibility check failed."
                        )
                    if report["status"] in ("needs_manifest", "needs_scopes"):
                        pending = mkt.stage_pending_update(store, rest[0], info, report)
                        public = {
                            k: v
                            for k, v in mkt.get_installed_plugin(store, rest[0]).items()
                            if k not in ("path", "absolute_path")
                        }
                        self._send(
                            200,
                            {
                                "plugin": public,
                                "changed": False,
                                "staged": pending,
                                "restarted": [],
                                "restart_errors": [],
                            },
                        )
                        return
                    current = info.get("current") or {}
                    rec, changed = mkt.install_plugin_with_result(
                        store,
                        rest[0],
                        marketplace=body.get("marketplace"),
                        trust_external=trust,
                        upgrade=True,
                        expected_digest=target["digest"],
                        expected_marketplace=target["marketplace"],
                        expected_source=target["marketplace_source"],
                        expected_official=target["official"],
                        expected_trusted=target["trusted"],
                        expected_current_digest=str(current.get("digest") or ""),
                        expected_current_version=str(current.get("version") or ""),
                        expected_current_marketplace=str(
                            current.get("marketplace") or ""
                        ),
                        expected_current_source=str(
                            current.get("marketplace_source") or ""
                        ),
                    )
                    restarted, restart_errors = self._restart_plugin_services(rec["id"])
                    error_text = "; ".join(
                        f"{item['id']}: {item['error']}" for item in restart_errors
                    )
                    mkt.finalize_plugin_activation(
                        store,
                        rec["id"],
                        error=error_text or None,
                        expected_digest=str(rec.get("digest") or ""),
                        expected_path=str(rec.get("path") or ""),
                        compatibility=report,
                    )
                else:
                    rec, changed = mkt.install_plugin_with_result(
                        store,
                        rest[0],
                        marketplace=body.get("marketplace"),
                        trust_external=trust,
                        upgrade=False,
                        expected_digest=expected_digest,
                        expected_marketplace=expected_marketplace,
                        expected_source=expected_source,
                        expected_official=expected_official,
                        expected_trusted=expected_trusted,
                        expected_current_digest=expected_current_digest,
                        expected_current_version=expected_current_version,
                        expected_current_marketplace=expected_current_marketplace,
                        expected_current_source=expected_current_source,
                    )
                    restarted = []
                    restart_errors = []
                    if changed:
                        mkt.finalize_plugin_activation(
                            store,
                            rec["id"],
                            expected_digest=str(rec.get("digest") or ""),
                            expected_path=str(rec.get("path") or ""),
                        )
                public = {
                    k: v
                    for k, v in mkt.get_installed_plugin(store, rec["id"]).items()
                    if k not in ("path", "absolute_path")
                }
            self._send(
                200,
                {
                    "plugin": public,
                    "changed": changed,
                    "staged": None,
                    "restarted": restarted,
                    "restart_errors": restart_errors,
                },
            )
            return
        if len(rest) == 2 and method == "POST" and rest[1] == "rollback":
            body = self._read_json()
            with self.daemon.lifecycle_lock:
                info = mkt.rollback_target_info(store, rest[0], to=body.get("to"))
                report = compatibility.preflight_update(
                    store, info, check_manifest=False
                )
                if report["status"] == "blocked":
                    raise RunnerError(
                        report["errors"][0]
                        if report["errors"]
                        else "Plugin compatibility check failed."
                    )
                rec = mkt.rollback_plugin(store, rest[0], to=body.get("to"))
                restarted, restart_errors = self._restart_plugin_services(rec["id"])
                error_text = "; ".join(
                    f"{item['id']}: {item['error']}" for item in restart_errors
                )
                mkt.finalize_plugin_activation(
                    store,
                    rec["id"],
                    error=error_text or None,
                    expected_digest=str(rec.get("digest") or ""),
                    expected_path=str(rec.get("path") or ""),
                    compatibility=report,
                )
                public = {
                    k: v
                    for k, v in mkt.get_installed_plugin(store, rec["id"]).items()
                    if k not in ("path", "absolute_path")
                }
            self._send(
                200,
                {
                    "plugin": public,
                    "restarted": restarted,
                    "restart_errors": restart_errors,
                },
            )
            return
        self._send(404, {"error": "Not found."})

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PATCH(self) -> None:  # noqa: N802
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")
