"""Command line interface for chavanni-runner."""

from __future__ import annotations

import argparse
import os
import signal
import sys
from typing import Any
from urllib.parse import quote

import httpx

from chavanni_runner.store import RunnerError, RunnerStore

DEFAULT_PORT = 4310


def _store(args: argparse.Namespace) -> RunnerStore:
    return RunnerStore(getattr(args, "home", None))


def _port(args: argparse.Namespace) -> int:
    raw = getattr(args, "port", None) or os.environ.get("CHAVANNI_RUNNER_PORT") or DEFAULT_PORT
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise RunnerError("Port must be an integer.") from exc
    if not 1 <= value <= 65535:
        raise RunnerError("Port must be between 1 and 65535.")
    return value


def _request(
    args: argparse.Namespace, method: str, path: str, body: Any = None, *, timeout: float = 30.0
) -> Any:
    store = _store(args)
    token = os.environ.get("CHAVANNI_RUNNER_TOKEN") or store.read_api_token()
    base = f"http://127.0.0.1:{_port(args)}"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with httpx.Client(base_url=base, timeout=timeout, trust_env=False) as client:
            response = client.request(method, path, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise RunnerError(
            f"Chavanni Runner is not reachable at {base}. Start `chavanni-runner serve` first. ({exc})"
        ) from exc
    try:
        data = response.json()
    except ValueError:
        data = {"error": response.text}
    if response.status_code >= 400:
        message = data.get("error") if isinstance(data, dict) else None
        raise RunnerError(str(message or f"Request failed ({response.status_code})."))
    return data


def _parse_env(values: list[str] | None) -> dict[str, str] | None:
    if not values:
        return None
    out: dict[str, str] = {}
    for item in values:
        if "=" not in item:
            raise RunnerError("--env must be KEY=VALUE.")
        key, value = item.split("=", 1)
        if not key:
            raise RunnerError("--env must be KEY=VALUE.")
        out[key] = value
    return out


def _cmd_serve(args: argparse.Namespace) -> int:
    from chavanni_runner.server import RunnerServer

    store = _store(args)
    port = _port(args)
    server = RunnerServer(store, port=port)
    print(f"Chavanni Runner local UI: {server.auth_url}")
    print(f"API: {server.base_url} · token file: {store.home / 'api_token'}")
    previous_term = None
    try:
        previous_term = signal.getsignal(signal.SIGTERM)

        def _handle_term(signum, frame):  # noqa: ANN001
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, _handle_term)
    except (ValueError, OSError):
        previous_term = None
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        if previous_term is not None:
            try:
                signal.signal(signal.SIGTERM, previous_term)
            except (ValueError, OSError):
                pass
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    data = _request(args, "GET", "/api/status")
    print(f"Runner version: {data.get('version')}")
    print(f"Instances: {data.get('instances')} ({data.get('running')} running)")
    print(f"Marketplaces: {data.get('marketplaces')}")
    print(
        f"Plugins: {data.get('plugins_installed')} installed / "
        f"{data.get('plugins_available')} available"
    )
    return 0


def _cmd_marketplace(args: argparse.Namespace) -> int:
    if args.action == "list":
        data = _request(args, "GET", "/api/marketplaces")
        for item in data.get("marketplaces", []):
            print(
                f"{item['name']}\t{item.get('title') or ''}\t{item.get('kind')}\t"
                f"{item.get('plugin_count')} plugin(s)\t{item.get('status')}\t"
                f"{item.get('source')}"
            )
            if item.get("error"):
                print(f"    last refresh error: {item['error']}")
        return 0
    if args.action == "add":
        data = _request(
            args,
            "POST",
            "/api/marketplaces",
            {"name": args.name, "source": args.source},
            timeout=210.0,
        )
        print(f"Added marketplace {data['marketplace']['name']}.")
        return 0
    if args.action == "update":
        data = _request(
            args, "POST", f"/api/marketplaces/{args.name}/update", {}, timeout=210.0
        )
        updated = data['marketplace']
        print(f"Updated marketplace {updated.get('name', args.name)} ({updated.get('status', 'ready')}).")
        if updated.get("error"):
            print(f"Refresh error: {updated['error']}", file=sys.stderr)
        return 0
    if args.action == "remove":
        _request(args, "DELETE", f"/api/marketplaces/{args.name}")
        print(f"Removed marketplace {args.name}.")
        return 0
    raise RunnerError("Unknown marketplace action.")



def _print_preview(data: dict[str, Any]) -> None:
    current = data.get("current")
    target = data.get("target") or {}
    if data.get("up_to_date") and current:
        print(
            f"Plugin {data.get('plugin_id')}: v{current.get('version')} "
            "(already at this snapshot)"
        )
        return
    print(
        f"Plugin {data.get('plugin_id')}: "
        + (f"v{current.get('version')} -> " if current else "")
        + f"v{target.get('version')}"
    )
    print(
        f"  Source: {target.get('marketplace')} ({target.get('marketplace_source') or 'local'})"
        + (" — changed" if data.get("source_changed") else "")
    )
    trust = "trusted" if target.get("trusted") else "untrusted (confirmation required)"
    if data.get("trust_downgrade"):
        trust += " — trust downgrade"
    elif data.get("trust_changed"):
        trust += " — trust changed"
    print(f"  Trust: {trust}")
    if data.get("blocked_reason"):
        print(f"  Blocked: {data['blocked_reason']}")
    manifest = data.get("manifest") or {}
    diff = manifest.get("diff") or {}
    if manifest.get("changed"):
        print("  Manifest changes (update Chavanni connection manifest when needed):")
        if diff.get("contract"):
            print(
                f"    contract: {diff['contract'].get('from')} -> "
                f"{diff['contract'].get('to')}"
            )
        for label, key in (("requires", "requires"), ("scopes", "scopes")):
            item = diff.get(key) or {}
            if item.get("added"):
                print(f"    + {label}: {', '.join(item['added'])}")
            if item.get("removed"):
                print(f"    - {label}: {', '.join(item['removed'])}")
        settings = diff.get("settings") or {}
        for label, key in (
            ("settings added", "added"),
            ("settings removed", "removed"),
            ("settings type changed", "type_changed"),
            ("settings changed", "changed"),
        ):
            if settings.get(key):
                print(f"    {label}: {', '.join(settings[key])}")
        actions = diff.get("actions") or {}
        for label, key in (
            ("actions added", "added"),
            ("actions removed", "removed"),
            ("actions changed", "changed"),
        ):
            if actions.get(key):
                print(f"    {label}: {', '.join(actions[key])}")
        limits = (diff.get("limits") or {}).get("changed") or []
        if limits:
            print(f"    limits changed: {', '.join(limits)}")
        if diff.get("other_changed"):
            print(f"    other fields changed: {', '.join(diff['other_changed'])}")
    elif manifest.get("version_only"):
        print("  Manifest content is unchanged (version-only bump).")
    runner = data.get("runner") or {}
    rdiff = runner.get("diff") or {}
    if runner.get("changed"):
        print("  Runner metadata changes:")
        if rdiff.get("mode"):
            print(f"    mode: {rdiff['mode'].get('from')} -> {rdiff['mode'].get('to')}")
        if rdiff.get("command"):
            print(f"    command: {rdiff['command'].get('from')} -> {rdiff['command'].get('to')}")
        env = rdiff.get("env") or {}
        if env.get("added"):
            print(f"    env added: {', '.join(env['added'])}")
        if env.get("removed"):
            print(f"    env removed: {', '.join(env['removed'])}")
        if rdiff.get("usage"):
            print(f"    usage: {rdiff['usage'].get('from')} -> {rdiff['usage'].get('to')}")
        if rdiff.get("schema"):
            print(f"    schema: {rdiff['schema'].get('from')} -> {rdiff['schema'].get('to')}")
        if rdiff.get("other_changed"):
            print(f"    other fields changed: {', '.join(rdiff['other_changed'])}")
    comp = data.get("compatibility") or {}
    if comp:
        status = str(comp.get("status") or "")
        if status and status != "ok":
            print(f"  Compatibility: {status}")
        for err in comp.get("errors") or []:
            print(f"    blocked: {err}")
        for warning in comp.get("warnings") or []:
            print(f"    warning: {warning}")
    if data.get("restart_required"):
        print(
            "  Restart affected running service instances: "
            + ", ".join(data.get("affected_instances") or [])
        )
    else:
        print("  No running service instances need restart.")


def _print_compatibility(plugin: dict[str, Any]) -> None:
    compat = plugin.get("compatibility") or {}
    if not isinstance(compat, dict):
        return
    status = str(compat.get("status") or "")
    if status and status not in ("ok", "not_applicable"):
        print(f"Compatibility: {status}")
    for warning in compat.get("warnings") or []:
        print(f"Warning: {warning}")


def _cmd_plugin(args: argparse.Namespace) -> int:
    if args.action == "manifest":
        data = _request(args, "GET", "/api/plugins")
        installed = next(
            (p for p in data.get("installed", []) if str(p.get("id")) == args.id),
            None,
        )
        pending = installed.get("pending_update") if installed else None
        if pending and pending.get("target_manifest_toml"):
            print(str(pending["target_manifest_toml"]), end="")
            return 0
        item = next(
            (p for p in data.get("available", []) if str(p.get("id")) == args.id),
            None,
        ) or installed
        if item is None:
            raise RunnerError(f"Plugin '{args.id}' was not found in the configured marketplaces.")
        text = str(item.get("manifest_toml") or "")
        if not text:
            raise RunnerError(f"Plugin '{args.id}' has no manifest available.")
        print(text, end="")
        return 0
    if args.action == "history":
        data = _request(args, "GET", f"/api/plugins/{args.id}/history")
        for entry in data.get("history", []):
            marker = "active" if entry.get("is_active") else "previous"
            print(
                f"{entry.get('version')}\t{str(entry.get('digest'))[:12]}\t"
                f"{entry.get('marketplace')}\t{entry.get('activation_status') or ''}\t"
                f"{marker}\t{entry.get('activated_at') or entry.get('installed_at') or ''}"
            )
            if entry.get("activation_error"):
                print(f"    error: {entry['activation_error']}")
        return 0
    if args.action == "list":
        data = _request(args, "GET", "/api/plugins")
        for item in data.get("available", []):
            marks = []
            if item.get("official"):
                marks.append("official" if item.get("trusted") else "official-untrusted")
            if item.get("installed"):
                marks.append("installed")
            elif item.get("installed_version"):
                marks.append(f"installed {item['installed_version']} (upgrade available)")
            print(
                f"{item['id']}\t{item['version']}\t{item['mode']}\t{item['marketplace']}\t"
                f"{item['name']}\t{', '.join(marks) or 'not installed'}"
            )
            if item.get("mode") == "tool" and item.get("usage"):
                print(f"    usage: {item['usage']}")
        for item in data.get("installed", []):
            pending = item.get("pending_update")
            if pending:
                target = pending.get("target") or {}
                print(
                    f"    staged update: {item['id']} v{target.get('version')} "
                    f"({pending.get('reason')})"
                )
        return 0
    if args.action in ("install", "upgrade"):
        if getattr(args, "dry_run", False):
            path = f"/api/plugins/{args.id}/preview"
            if args.marketplace:
                path += "?marketplace=" + quote(args.marketplace)
            _print_preview(_request(args, "GET", path))
            return 0
        body: dict[str, Any] = {"trust": bool(args.trust), "upgrade": args.action == "upgrade"}
        if args.marketplace:
            body["marketplace"] = args.marketplace
        data = _request(args, "POST", f"/api/plugins/{args.id}/{args.action}", body)
        staged = data.get("staged")
        if staged:
            target = staged.get("target") or {}
            comp = staged.get("compatibility") or {}
            print(
                f"Update staged for plugin {data['plugin']['id']}: v{target.get('version')} "
                f"({staged.get('reason')}). Current active snapshot stays v{data['plugin']['version']}."
            )
            if staged.get("reason") == "needs_manifest":
                for item in comp.get("needs_manifest") or []:
                    print(
                        f"  Update the connection manifest in Chavanni Settings → Connections "
                        f"for {item.get('name') or item.get('id')} ({item.get('url')})."
                    )
                print(
                    "  Use `chavanni-runner plugin manifest "
                    f"{data['plugin']['id']}` for the new manifest, then rerun this command "
                    "or click Check & activate in the runner UI."
                )
            else:
                for item in comp.get("needs_scopes") or []:
                    print(
                        f"  Approve new scope(s) {', '.join(item.get('pending_scopes') or [])} "
                        f"for {item.get('name') or item.get('id')} at {item.get('url')}."
                    )
                print("  Then rerun this command or click Check & activate in the runner UI.")
            for warning in comp.get("warnings") or []:
                print(f"Warning: {warning}")
            return 0
        verb = "Upgraded" if args.action == "upgrade" else "Installed"
        print(f"{verb} plugin {data['plugin']['id']} ({data['plugin']['version']}).")
        if data.get("restarted"):
            print("Restarted: " + ", ".join(data["restarted"]))
        _print_compatibility(data.get("plugin") or {})
        errors = data.get("restart_errors") or []
        if errors:
            sys.stdout.flush()
            for item in errors:
                print(
                    f"Restart failed for {item.get('id')}: {item.get('error')}",
                    file=sys.stderr,
                )
            sys.stderr.flush()
            raise RunnerError(
                "Plugin updated, but one or more running instances could not restart; "
                "check their logs and restore/roll back the plugin if needed."
            )
        return 0
    if args.action == "rollback":
        body: dict[str, Any] = {}
        if getattr(args, "to", None):
            body["to"] = args.to
        data = _request(args, "POST", f"/api/plugins/{args.id}/rollback", body)
        print(f"Rolled back plugin {data['plugin']['id']} to {data['plugin']['version']}.")
        if data.get("restarted"):
            print("Restarted: " + ", ".join(data["restarted"]))
        _print_compatibility(data.get("plugin") or {})
        errors = data.get("restart_errors") or []
        if errors:
            sys.stdout.flush()
            for item in errors:
                print(
                    f"Restart failed for {item.get('id')}: {item.get('error')}",
                    file=sys.stderr,
                )
            sys.stderr.flush()
            raise RunnerError(
                "Plugin rolled back, but one or more running instances could not restart; "
                "check their logs and restart them."
            )
        return 0
    if args.action == "uninstall":
        _request(args, "DELETE", f"/api/plugins/{args.id}")
        print(f"Uninstalled plugin {args.id}.")
        return 0
    raise RunnerError("Unknown plugin action.")


def _print_instance(item: dict[str, Any]) -> None:
    runtime = item.get("runtime") or {}
    print(
        f"{item['id']}\t{item['name']}\tplugin={item['plugin_id']} {item['plugin_version']}\t"
        f"{runtime.get('status', 'stopped')}\tdesired={item.get('desired_state')}"
    )
    if runtime.get("pid"):
        uptime = runtime.get("uptime_seconds")
        suffix = f", up {uptime}s" if uptime is not None else ""
        print(f"    pid {runtime['pid']} ({item['plugin_mode']}{suffix})")


def _cmd_instance(args: argparse.Namespace) -> int:
    if args.action == "list":
        data = _request(args, "GET", "/api/instances")
        for item in data.get("instances", []):
            _print_instance(item)
        return 0
    if args.action == "show":
        _print_instance(_request(args, "GET", f"/api/instances/{args.id}"))
        return 0
    if args.action == "add":
        token = args.token or os.environ.get("CHAVANNI_TOKEN", "")
        if not token:
            raise RunnerError("Provide --token or set CHAVANNI_TOKEN.")
        body = {
            "name": args.name,
            "plugin_id": args.plugin,
            "chavanni_url": args.url,
            "extension_id": args.extension_id,
            "token": token,
            "env": _parse_env(args.env),
            "start": bool(args.start),
        }
        if getattr(args, "workdir", None) is not None:
            body["workdir"] = args.workdir
        data = _request(args, "POST", "/api/instances", body)
        _print_instance(data)
        return 0
    if args.action == "update":
        body: dict[str, Any] = {}
        if args.name is not None:
            body["name"] = args.name
        if args.url is not None:
            body["chavanni_url"] = args.url
        if args.extension_id is not None:
            body["extension_id"] = args.extension_id
        if args.token is not None:
            body["token"] = args.token
        env = _parse_env(args.env)
        if env is not None:
            body["env"] = env
        if getattr(args, "workdir", None) is not None:
            body["workdir"] = args.workdir
        data = _request(args, "PATCH", f"/api/instances/{args.id}", body)
        _print_instance(data)
        return 0
    if args.action == "remove":
        _request(args, "DELETE", f"/api/instances/{args.id}")
        print(f"Removed instance {args.id}.")
        return 0
    if args.action in ("start", "stop", "restart"):
        body: dict[str, Any] = {}
        if args.action == "start" and getattr(args, "arg", None):
            body["arguments"] = list(args.arg)
        data = _request(args, "POST", f"/api/instances/{args.id}/{args.action}", body)
        _print_instance(data)
        return 0
    if args.action == "logs":
        data = _request(args, "GET", f"/api/instances/{args.id}/logs?lines={args.lines}")
        text = str(data.get("text") or "")
        if text:
            print(text)
        return 0
    raise RunnerError("Unknown instance action.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="chavanni-runner",
        description="Optional local runner for Chavanni extensions and marketplaces.",
    )
    parser.add_argument("--home", help="Runner home directory (default ~/.config/chavanni-runner)")
    parser.add_argument("--port", type=int, default=None, help="Local daemon port (default 4310)")
    sub = parser.add_subparsers(dest="command", required=True)
    p_serve = sub.add_parser("serve", help="Run the local runner daemon + UI (foreground)")
    p_serve.set_defaults(func=_cmd_serve)
    p_status = sub.add_parser("status", help="Show runner status")
    p_status.set_defaults(func=_cmd_status)

    p_mkt = sub.add_parser("marketplace", help="Manage extension marketplaces")
    mkt_sub = p_mkt.add_subparsers(dest="action", required=True)
    mkt_sub.add_parser("list")
    p_mkt_add = mkt_sub.add_parser("add")
    p_mkt_add.add_argument("name")
    p_mkt_add.add_argument("source", help="Local directory or https/ssh git URL")
    p_mkt_up = mkt_sub.add_parser("update")
    p_mkt_up.add_argument("name")
    p_mkt_rm = mkt_sub.add_parser("remove")
    p_mkt_rm.add_argument("name")
    p_mkt.set_defaults(func=_cmd_marketplace)

    p_plug = sub.add_parser("plugin", help="Browse/install plugins")
    plug_sub = p_plug.add_subparsers(dest="action", required=True)
    plug_sub.add_parser("list")
    p_manifest = plug_sub.add_parser("manifest", help="Print a plugin manifest for Connections")
    p_manifest.add_argument("id")
    for action in ("install", "upgrade"):
        p_inst = plug_sub.add_parser(action)
        p_inst.add_argument("id")
        p_inst.add_argument("--marketplace")
        p_inst.add_argument(
            "--dry-run",
            action="store_true",
            help="Show the update preview without installing or switching snapshots",
        )
        p_inst.add_argument(
            "--trust",
            action="store_true",
            help="Confirm trust for external marketplace plugins that execute third-party code",
        )
    p_history = plug_sub.add_parser("history", help="List active and retained plugin snapshots")
    p_history.add_argument("id")
    p_rollback = plug_sub.add_parser("rollback", help="Roll back to a retained plugin snapshot")
    p_rollback.add_argument("id")
    p_rollback.add_argument("--to", help="Version or digest to restore (default: previous snapshot)")
    p_uninst = plug_sub.add_parser("uninstall")
    p_uninst.add_argument("id")
    p_plug.set_defaults(func=_cmd_plugin)

    p_insts = sub.add_parser("instance", help="Manage extension instances")
    inst_sub = p_insts.add_subparsers(dest="action", required=True)
    inst_sub.add_parser("list")
    p_show = inst_sub.add_parser("show")
    p_show.add_argument("id")
    p_add = inst_sub.add_parser("add")
    p_add.add_argument("name")
    p_add.add_argument("--plugin", required=True)
    p_add.add_argument("--url", required=True)
    p_add.add_argument("--extension-id", required=True)
    p_add.add_argument("--token", default=None)
    p_add.add_argument("--env", action="append", default=[], metavar="KEY=VALUE")
    p_add.add_argument("--workdir", default=None, help="Tool working directory (default: home)")
    p_add.add_argument("--start", action="store_true")
    p_upd = inst_sub.add_parser("update")
    p_upd.add_argument("id")
    p_upd.add_argument("--name")
    p_upd.add_argument("--url")
    p_upd.add_argument("--extension-id")
    p_upd.add_argument("--token")
    p_upd.add_argument("--env", action="append", default=[], metavar="KEY=VALUE")
    p_upd.add_argument("--workdir", help="Tool working directory (empty string resets to home)")
    p_rm = inst_sub.add_parser("remove")
    p_rm.add_argument("id")
    for action in ("start", "stop", "restart"):
        p_act = inst_sub.add_parser(action)
        p_act.add_argument("id")
        if action == "start":
            p_act.add_argument(
                "--arg",
                action="append",
                default=[],
                metavar="ARG",
                help="Argument to pass to a tool plugin (repeat for multiple arguments)",
            )
    p_logs = inst_sub.add_parser("logs")
    p_logs.add_argument("id")
    p_logs.add_argument("--lines", type=int, default=200)
    p_insts.set_defaults(func=_cmd_instance)

    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except RunnerError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
