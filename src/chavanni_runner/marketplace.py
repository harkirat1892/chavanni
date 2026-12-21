"""Marketplace snapshots and plugin installation for chavanni-runner."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import time
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from chavanni_runner.config import (
    OFFICIAL_CACHE_NAME,
    OFFICIAL_MARKETPLACE_NAME,
    official_marketplace_config,
)
from chavanni_runner.store import RunnerError, RunnerStore, utc_now

MARKETPLACE_SCHEMA = "chavanni-marketplace/1"
PLUGIN_META_SCHEMA = "chavanni-runner-plugin/1"
# Active snapshot plus at most two previous snapshots are retained.
PLUGIN_SNAPSHOT_HISTORY_LIMIT = 2
_RESERVED_MARKETPLACE_NAMES = frozenset(
    {OFFICIAL_MARKETPLACE_NAME, OFFICIAL_CACHE_NAME, "bundled", "official"}
)
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
_RESERVED_ENV = frozenset(
    {
        "CHAVANNI_URL",
        "CHAVANNI_TOKEN",
        "CHAVANNI_EXTENSION_ID",
        "CHAVANNI_EXTENSION_VERSION",
        "PATH",
        "HOME",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "DYLD_INSERT_LIBRARIES",
        "DYLD_LIBRARY_PATH",
        "PYTHONPATH",
        "PYTHONHOME",
        "PYTHONSTARTUP",
        "NODE_OPTIONS",
        "PERL5LIB",
        "RUBYLIB",
    }
)
_SKIP_COPY_NAMES = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        ".tox",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "node_modules",
        "dist",
        "build",
    }
)
_DENIED_ENV_PREFIXES = (
    "LD_",
    "DYLD_",
    "PYTHON",
    "GIT_",
    "PERL",
    "RUBY",
    "NODE_",
    "BASH_",
    "SSH_",
)
_DENIED_ENV_NAMES = frozenset(
    {
        "GCONV_PATH",
        "GLIBC_TUNABLES",
        "ENV",
        "LOCPATH",
        "NLSPATH",
        "HOSTALIASES",
        "MALLOC_TRACE",
        "RESOURCE_NAME",
        "SHELL",
        "IFS",
        "CDPATH",
        "PROMPT_COMMAND",
    }
)


def _utc() -> str:
    return utc_now()


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    offset = 0
    while offset < len(view):
        written = os.write(fd, view[offset:])
        if written <= 0:
            raise OSError("short write while copying extension file")
        offset += written


def _copy_tree_fd(src_fd: int, dest_fd: int) -> None:
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow
    for name in sorted(os.listdir(src_fd)):
        if (
            name in _SKIP_COPY_NAMES
            or name.endswith((".pyc", ".egg-info"))
            or name in (".", "..")
        ):
            continue
        try:
            info = os.stat(name, dir_fd=src_fd, follow_symlinks=False)
        except OSError as exc:
            raise RunnerError(f"Could not stat extension source entry {name}: {exc}") from exc
        if stat.S_ISLNK(info.st_mode):
            raise RunnerError(f"Refusing symbolic link in extension source: {name}")
        if stat.S_ISDIR(info.st_mode):
            try:
                os.mkdir(name, 0o700, dir_fd=dest_fd)
                src_child = os.open(name, dir_flags, dir_fd=src_fd)
                try:
                    dest_child = os.open(name, dir_flags, dir_fd=dest_fd)
                    try:
                        _copy_tree_fd(src_child, dest_child)
                    finally:
                        os.close(dest_child)
                finally:
                    os.close(src_child)
            except RunnerError:
                raise
            except OSError as exc:
                raise RunnerError(f"Could not copy extension directory {name}: {exc}") from exc
        elif stat.S_ISREG(info.st_mode):
            src_file = None
            dest_file = None
            try:
                src_file = os.open(name, os.O_RDONLY | nofollow, dir_fd=src_fd)
                opened = os.fstat(src_file)
                if not stat.S_ISREG(opened.st_mode):
                    raise RunnerError(f"Refusing non-regular extension file: {name}")
                dest_mode = 0o600 | (stat.S_IMODE(opened.st_mode) & 0o100)
                dest_file = os.open(
                    name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow,
                    dest_mode,
                    dir_fd=dest_fd,
                )
                while True:
                    chunk = os.read(src_file, 65536)
                    if not chunk:
                        break
                    _write_all(dest_file, chunk)
                os.fsync(dest_file)
            except RunnerError:
                raise
            except OSError as exc:
                raise RunnerError(f"Could not copy extension file {name}: {exc}") from exc
            finally:
                if dest_file is not None:
                    os.close(dest_file)
                if src_file is not None:
                    os.close(src_file)
        else:
            raise RunnerError(f"Refusing non-regular file in extension source: {name}")


def _safe_copy_tree(src: Path, dest: Path) -> None:
    """Copy a directory tree using descriptor-relative IO; reject links/special files."""
    if src.is_symlink() or not src.is_dir():
        raise RunnerError(f"Plugin/marketplace source is not a real directory: {src}")
    if dest.is_symlink():
        raise RunnerError("Refusing to write through a symbolic link.")
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(dest, 0o700)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow
    try:
        src_fd = os.open(src, dir_flags)
    except OSError as exc:
        raise RunnerError(f"Could not open extension source {src}: {exc}") from exc
    try:
        dest_fd = os.open(dest, dir_flags)
    except OSError as exc:
        os.close(src_fd)
        raise RunnerError(f"Could not open install destination {dest}: {exc}") from exc
    try:
        _copy_tree_fd(src_fd, dest_fd)
    finally:
        os.close(dest_fd)
        os.close(src_fd)


def _validate_tree_no_links(root: Path) -> None:
    """Reject symlinks/special files anywhere in a fetched marketplace snapshot."""
    if root.is_symlink() or not root.is_dir():
        raise RunnerError(f"Marketplace snapshot is not a real directory: {root}")
    for base, dirs, files in os.walk(root, followlinks=False, onerror=lambda err: (_ for _ in ()).throw(RunnerError(str(err)))):
        base_path = Path(base)
        for name in [*dirs, *files]:
            path = base_path / name
            try:
                info = os.lstat(path)
            except OSError as exc:
                raise RunnerError(f"Could not inspect marketplace entry {name}: {exc}") from exc
            if stat.S_ISLNK(info.st_mode):
                raise RunnerError(f"Symbolic link is not allowed in marketplace: {name}")
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise RunnerError(f"Special file is not allowed in marketplace: {name}")
        # Do not descend into git metadata (already removed for git snapshots).
        dirs[:] = [d for d in dirs if d not in _SKIP_COPY_NAMES]


def _redact_source(source: str) -> str:
    text = re.sub(r"(https?://)[^/@\s]+@", r"\1***@", str(source))
    return re.sub(r"(?i)(token|password|secret)=([^&\s]+)", r"\1=***", text)



def _rel_inside(root: Path, rel: object) -> Path:
    if not isinstance(rel, str) or not rel.strip():
        raise RunnerError("Path must be a non-empty relative path.")
    if "\x00" in rel:
        raise RunnerError("Path contains a NUL byte.")
    if rel.startswith("/") or "\\" in rel or rel.startswith("~"):
        raise RunnerError(f"Path must be relative and inside the marketplace: {rel!r}")
    parts = Path(rel).parts
    if any(part in ("..", "") for part in parts):
        raise RunnerError(f"Path escapes the marketplace: {rel!r}")
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise RunnerError(f"Symbolic links are not allowed in marketplace paths: {rel!r}")
    try:
        resolved = current.resolve()
        root_resolved = root.resolve()
    except OSError as exc:
        raise RunnerError(f"Could not resolve path {rel!r}: {exc}") from exc
    if resolved != root_resolved and root_resolved not in resolved.parents:
        raise RunnerError(f"Path escapes the marketplace: {rel!r}")
    return current


def _validate_env_name(name: object) -> str:
    text = str(name or "")
    if (
        not _ENV_RE.match(text)
        or text in _RESERVED_ENV
        or text in _DENIED_ENV_NAMES
        or text.startswith(_DENIED_ENV_PREFIXES)
    ):
        raise RunnerError(
            f"Unsupported/unsafe environment variable name in runner.json: {text!r}"
        )
    return text


def _plugin_digest(folder: Path) -> str:
    """Digest plugin tree using the same skip/exec normalization as safe copying."""
    h = hashlib.sha256()
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow
    try:
        root_fd = os.open(folder, dir_flags)
    except OSError as exc:
        raise RunnerError(f"Could not open plugin folder {folder}: {exc}") from exc

    def walk(fd: int, rel: str) -> None:
        for name in sorted(os.listdir(fd)):
            if (
            name in _SKIP_COPY_NAMES
            or name.endswith((".pyc", ".egg-info"))
            or name in (".", "..")
        ):
                continue
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            child_rel = f"{rel}/{name}" if rel else name
            if stat.S_ISLNK(info.st_mode):
                raise RunnerError(f"Symbolic link in plugin folder: {child_rel}")
            if stat.S_ISDIR(info.st_mode):
                h.update(
                    b"D"
                    + len(child_rel).to_bytes(8, "big")
                    + child_rel.encode("utf-8", "surrogateescape")
                )
                child_fd = os.open(name, dir_flags, dir_fd=fd)
                try:
                    walk(child_fd, child_rel)
                finally:
                    os.close(child_fd)
            elif stat.S_ISREG(info.st_mode):
                h.update(
                    b"F"
                    + len(child_rel).to_bytes(8, "big")
                    + child_rel.encode("utf-8", "surrogateescape")
                    + (b"x" if stat.S_IMODE(info.st_mode) & 0o100 else b"-")
                )
                file_fd = os.open(name, os.O_RDONLY | nofollow, dir_fd=fd)
                try:
                    opened = os.fstat(file_fd)
                    if not stat.S_ISREG(opened.st_mode):
                        raise RunnerError(f"Non-regular plugin file: {child_rel}")
                    h.update(int(opened.st_size).to_bytes(8, "big"))
                    remaining = opened.st_size
                    while remaining > 0:
                        chunk = os.read(file_fd, min(65536, remaining))
                        if not chunk:
                            raise RunnerError(f"Short read while hashing plugin file: {child_rel}")
                        h.update(chunk)
                        remaining -= len(chunk)
                finally:
                    os.close(file_fd)
            else:
                raise RunnerError(f"Special file in plugin folder: {child_rel}")

    try:
        walk(root_fd, "")
    except OSError as exc:
        raise RunnerError(f"Could not read plugin folder {folder}: {exc}") from exc
    finally:
        os.close(root_fd)
    return h.hexdigest()


def _verify_snapshot_contents(root: Path, expected_digest: str, *, label: str) -> None:
    """Strictly inspect every entry (including normally skipped cache names) and verify digest."""
    if root.is_symlink() or not root.is_dir():
        raise RunnerError(f"{label} is missing or unsafe.")

    def walk(directory: Path, rel: str) -> None:
        try:
            names = sorted(os.listdir(directory))
        except OSError as exc:
            raise RunnerError(f"Could not inspect {label}: {exc}") from exc
        for name in names:
            if name in (".", ".."):
                continue
            child_rel = f"{rel}/{name}" if rel else name
            path = directory / name
            try:
                info = os.lstat(path)
            except OSError as exc:
                raise RunnerError(f"Could not inspect {label} entry {child_rel}: {exc}") from exc
            if stat.S_ISLNK(info.st_mode):
                raise RunnerError(f"{label} contains a symbolic link: {child_rel}")
            if name in _SKIP_COPY_NAMES or name.endswith((".pyc", ".egg-info")):
                raise RunnerError(
                    f"{label} contains unexpected cache/content entry: {child_rel}"
                )
            if stat.S_ISDIR(info.st_mode):
                walk(path, child_rel)
            elif not stat.S_ISREG(info.st_mode):
                raise RunnerError(f"{label} contains a special file: {child_rel}")

    walk(root, "")
    try:
        actual = _plugin_digest(root)
    except RunnerError as exc:
        raise RunnerError(f"{label} failed its integrity check: {exc}") from exc
    if actual != expected_digest:
        raise RunnerError(f"{label} failed its integrity check.")



def _validate_plugin_folder(root: Path, entry: dict[str, Any]) -> dict[str, Any]:
    pid = str(entry.get("id") or "")
    name = entry.get("name")
    version = str(entry.get("version") or "")
    description = entry.get("description", "")
    if not pid or not name or not isinstance(name, str) or len(name) > 200:
        raise RunnerError(f"Plugin entry {pid!r} needs id and name.")
    if not version or len(version) > 40:
        raise RunnerError(f"Plugin {pid!r} needs a version.")
    if not isinstance(description, str) or len(description) > 1000:
        raise RunnerError(f"Plugin {pid!r} description must be text.")
    rel = entry.get("path")
    folder = _rel_inside(root, rel)
    if not folder.is_dir():
        raise RunnerError(f"Plugin {pid!r} path is not a directory: {rel!r}")
    manifest_path = folder / "chavanni-extension.toml"
    runner_path = folder / "runner.json"
    for path in (manifest_path, runner_path):
        if path.is_symlink() or not path.is_file():
            raise RunnerError(f"Plugin {pid!r} is missing {path.name}.")
    try:
        manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise RunnerError(f"Plugin {pid!r} manifest is invalid: {exc}") from exc
    if not isinstance(manifest, dict):
        raise RunnerError(f"Plugin {pid!r} manifest must be a TOML table.")
    if manifest.get("id") != pid:
        raise RunnerError(f"Plugin {pid!r} manifest id is {manifest.get('id')!r}.")
    if str(manifest.get("version") or "") != version:
        raise RunnerError(f"Plugin {pid!r} manifest version does not match marketplace.")
    if manifest.get("contract") != "chavanni/1":
        raise RunnerError(f"Plugin {pid!r} manifest contract must be chavanni/1.")
    try:
        meta = json.loads(runner_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        raise RunnerError(f"Plugin {pid!r} runner.json is invalid: {exc}") from exc
    if not isinstance(meta, dict) or meta.get("schema") != PLUGIN_META_SCHEMA:
        raise RunnerError(f"Plugin {pid!r} runner.json schema must be {PLUGIN_META_SCHEMA}.")
    mode = meta.get("mode")
    if mode not in ("service", "tool"):
        raise RunnerError(f"Plugin {pid!r} runner.json mode must be service or tool.")
    cmd = meta.get("command")
    if (
        not isinstance(cmd, list)
        or not cmd
        or not all(isinstance(x, str) and x.strip() for x in cmd)
    ):
        raise RunnerError(f"Plugin {pid!r} command must be a non-empty string list.")
    first = cmd[0]
    if first.startswith("/") or "\\" in first or ".." in Path(first).parts:
        raise RunnerError(f"Plugin {pid!r} command must not use an absolute/escaping path.")
    if "/" in first:
        executable = _rel_inside(folder, first)
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise RunnerError(f"Plugin {pid!r} relative command is not executable: {first}")
    env_raw = meta.get("env", [])
    if not isinstance(env_raw, list) or not all(isinstance(x, str) for x in env_raw):
        raise RunnerError(f"Plugin {pid!r} env must be a list of variable names.")
    env = [_validate_env_name(x) for x in env_raw]
    usage = meta.get("usage")
    if mode == "tool" and (not isinstance(usage, str) or not usage.strip()):
        raise RunnerError(f"Tool plugin {pid!r} needs a non-empty usage string.")
    if usage is not None and not isinstance(usage, str):
        raise RunnerError(f"Plugin {pid!r} usage must be text.")
    return {
        "id": pid,
        "name": str(name),
        "version": version,
        "description": description,
        "path": folder,
        "manifest_path": manifest_path,
        "manifest_toml": manifest_path.read_text(encoding="utf-8"),
        "runner_path": runner_path,
        "mode": mode,
        "command": list(cmd),
        "env": env,
        "usage": usage,
        "runner_meta": meta,
        "digest": _plugin_digest(folder),
    }


def _validate_marketplace_root(
    root: Path, *, require_canonical_name: bool = True
) -> dict[str, Any]:
    if root.is_symlink() or not root.is_dir():
        raise RunnerError(f"Marketplace source is not a real directory: {root}")
    index_path = root / "chavanni-marketplace.json"
    if not index_path.is_file() and not require_canonical_name:
        index_path = root / "marketplace.json"
    if index_path.is_symlink() or not index_path.is_file():
        raise RunnerError("Marketplace is missing chavanni-marketplace.json.")
    try:
        raw = index_path.read_text(encoding="utf-8")
        if len(raw) > 2_000_000:
            raise RunnerError("Marketplace index is too large.")
        index = json.loads(raw)
    except RunnerError:
        raise
    except (OSError, ValueError) as exc:
        raise RunnerError(f"Marketplace index is invalid: {exc}") from exc
    if not isinstance(index, dict) or index.get("schema") != MARKETPLACE_SCHEMA:
        raise RunnerError(f"Marketplace index schema must be {MARKETPLACE_SCHEMA}.")
    marketplace_name = index.get("name")
    if not isinstance(marketplace_name, str) or not marketplace_name.strip():
        raise RunnerError("Marketplace index needs a name.")
    entries = index.get("plugins")
    if not isinstance(entries, list) or not entries:
        raise RunnerError("Marketplace index plugins must be a non-empty list.")
    plugins: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise RunnerError("Marketplace plugin entries must be objects.")
        pid = str(entry.get("id") or "")
        if not pid or not _NAME_RE.match(pid) or pid in seen:
            raise RunnerError(f"Invalid or duplicate plugin id in marketplace: {pid!r}.")
        seen.add(pid)
        plugin = _validate_plugin_folder(root, entry)
        plugin["marketplace_index"] = index
        plugins.append(plugin)
    return {"root": root, "index": index, "plugins": plugins}


def _official_entry(store: RunnerStore, rec: dict[str, Any]) -> dict[str, Any]:
    status = str(rec.get("status") or "pending")
    error = rec.get("error")
    spec: dict[str, Any] | None = None
    if status == "ready":
        try:
            spec = _validate_marketplace_root(
                store.official_cache(), require_canonical_name=True
            )
        except (RunnerError, OSError) as exc:
            status = "error"
            error = str(exc)
            spec = None
    index = spec["index"] if spec is not None else {}
    return {
        "name": OFFICIAL_MARKETPLACE_NAME,
        "title": str(index.get("name") or "Chavanni Extensions"),
        "description": str(index.get("description") or ""),
        "source": str(rec.get("source") or ""),
        "kind": str(rec.get("kind") or ""),
        "official": True,
        "trusted": bool(rec.get("trusted")),
        "status": status,
        "error": error,
        "updated_at": rec.get("updated_at"),
        "spec": spec,
    }


def _official_name_for(rec: dict[str, Any]) -> str:
    return str(rec.get("name") or "")


def _official_spec_for_state(store: RunnerStore, state: dict[str, Any]) -> dict[str, Any] | None:
    rec = state.get("official_marketplace")
    if not isinstance(rec, dict) or rec.get("status") != "ready":
        return None
    try:
        return _validate_marketplace_root(
            store.official_cache(), require_canonical_name=True
        )
    except (RunnerError, OSError):
        return None


def _custom_marketplace_spec(store: RunnerStore, rec: dict[str, Any]) -> dict[str, Any]:
    name = str(rec.get("name") or "")
    cache = _safe_path_under(
        store.home / "marketplaces", [name, "snapshot"], label="Marketplace snapshot"
    )
    if cache.is_symlink() or not cache.is_dir():
        raise RunnerError(f"Marketplace '{name}' snapshot is missing.")
    return _validate_marketplace_root(cache, require_canonical_name=True)


def _all_marketplaces_locked(store: RunnerStore, state: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    official = state.get("official_marketplace")
    if isinstance(official, dict):
        result.append(_official_entry(store, official))
    for rec in state.get("marketplaces", []):
        if not isinstance(rec, dict):
            continue
        spec = _custom_marketplace_spec(store, rec)
        result.append(
            {
                "name": str(rec["name"]),
                "title": str(spec["index"].get("name") or rec["name"]),
                "description": str(spec["index"].get("description") or ""),
                "source": str(rec.get("source") or ""),
                "kind": str(rec.get("kind") or "path"),
                "official": False,
                "trusted": False,
                "status": "ready",
                "error": None,
                "updated_at": rec.get("updated_at"),
                "spec": spec,
            }
        )
    return result


def list_marketplaces(store: RunnerStore) -> list[dict[str, Any]]:
    ensure_official_marketplace(store)
    with store._file_lock():
        state = store._load_locked()
        out = []
        for entry in _all_marketplaces_locked(store, state):
            item = {k: v for k, v in entry.items() if k != "spec"}
            item["plugin_count"] = (
                len(entry["spec"]["plugins"]) if entry.get("spec") is not None else 0
            )
            out.append(item)
        return out


def _installed_matches_target(
    existing: dict[str, Any] | None, target: dict[str, Any]
) -> bool:
    if not existing:
        return False
    old_source = str(existing.get("marketplace_source") or "")
    new_source = str(target.get("marketplace_source") or "")
    source_same = not old_source or old_source == new_source
    return bool(
        str(existing.get("version")) == str(target.get("version"))
        and str(existing.get("digest")) == str(target.get("digest"))
        and existing.get("marketplace") == target.get("marketplace")
        and bool(existing.get("official")) == bool(target.get("official"))
        and bool(existing.get("trusted")) == bool(target.get("trusted"))
        and source_same
    )


def _all_plugins_locked(store: RunnerStore, state: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    installed = {
        str(pid): bundle["active"]
        for pid, bundle in state.get("plugins", {}).items()
        if isinstance(bundle, dict) and isinstance(bundle.get("active"), dict)
    }
    for market in _all_marketplaces_locked(store, state):
        if market.get("spec") is None:
            continue
        mname = market["name"]
        for plugin in market["spec"]["plugins"]:
            pid = plugin["id"]
            if pid in seen:
                raise RunnerError(
                    f"Plugin id '{pid}' is provided by both '{seen[pid]}' and '{mname}'. "
                    "Remove the conflicting marketplace or plugin."
                )
            seen[pid] = mname
            inst = installed.get(pid)
            target = {
                "id": pid,
                "name": plugin["name"],
                "version": plugin["version"],
                "description": plugin["description"],
                "marketplace": mname,
                "marketplace_title": market["title"],
                "marketplace_source": str(market.get("source") or ""),
                "mode": plugin["mode"],
                "command": plugin["command"],
                "env": plugin["env"],
                "usage": plugin["usage"],
                "manifest_toml": plugin["manifest_toml"],
                "digest": plugin["digest"],
                "official": bool(market.get("official")),
                "trusted": bool(market.get("trusted")),
            }
            installed_match = _installed_matches_target(inst, target)
            target["installed"] = installed_match
            target["installed_version"] = inst.get("version") if inst else None
            target["upgrade_available"] = bool(inst and not installed_match)
            entries.append(target)
    return entries


def list_plugins(store: RunnerStore) -> list[dict[str, Any]]:
    ensure_official_marketplace(store)
    with store._file_lock():
        state = store._load_locked()
        return _all_plugins_locked(store, state)


def _active_plugins_locked(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        bundle["active"]
        for bundle in state.get("plugins", {}).values()
        if isinstance(bundle, dict) and isinstance(bundle.get("active"), dict)
    ]


def installed_plugins(store: RunnerStore) -> list[dict[str, Any]]:
    with store._file_lock():
        state = store._load_locked()
        out = []
        for rec in _active_plugins_locked(state):
            item = dict(rec)
            item["absolute_path"] = str(_plugin_record_path(store, rec))
            out.append(item)
        return out


def get_installed_plugin(store: RunnerStore, plugin_id: str) -> dict[str, Any]:
    with store._file_lock():
        state = store._load_locked()
        bundle = state.get("plugins", {}).get(plugin_id)
        if not isinstance(bundle, dict) or not isinstance(bundle.get("active"), dict):
            raise RunnerError(f"Plugin '{plugin_id}' is not installed.")
        rec = dict(bundle["active"])
        rec["absolute_path"] = str(_plugin_record_path(store, rec))
        return rec


def plugin_history(store: RunnerStore, plugin_id: str) -> list[dict[str, Any]]:
    with store._file_lock():
        state = store._load_locked()
        bundle = state.get("plugins", {}).get(plugin_id)
        if not isinstance(bundle, dict) or not isinstance(bundle.get("active"), dict):
            raise RunnerError(f"Plugin '{plugin_id}' is not installed.")
        active = dict(bundle["active"])
        active["is_active"] = True
        out = [active]
        for rec in reversed(bundle.get("history", [])):
            if isinstance(rec, dict):
                item = dict(rec)
                item["is_active"] = False
                out.append(item)
        return out


def _safe_path_under(base: Path, parts: list[str], *, label: str) -> Path:
    current = base
    if base.is_symlink():
        raise RunnerError(f"{label} base must not be a symbolic link.")
    for part in parts:
        if part in ("", ".", "..") or "/" in part or "\\" in part:
            raise RunnerError(f"{label} path contains an unsafe component.")
        current = current / part
        if current.is_symlink():
            raise RunnerError(f"{label} path must not contain symbolic links.")
    return current


def _plugin_snapshot_path(store: RunnerStore, record: dict[str, Any]) -> Path:
    rel = str(record.get("path") or "")
    if not rel or rel.startswith("/"):
        raise RunnerError("Installed plugin path is invalid.")
    parts = Path(rel).parts
    expected_parent = store.plugin_dir(
        str(record.get("id") or ""),
        str(record.get("version") or ""),
        str(record.get("digest") or ""),
    )
    try:
        expected_rel = expected_parent.relative_to(store.home)
    except ValueError as exc:
        raise RunnerError("Installed plugin path is invalid.") from exc
    if parts != expected_rel.parts:
        raise RunnerError("Installed plugin path does not match its recorded identity.")
    plugins_root = store.home / "plugins"
    return _safe_path_under(plugins_root, list(parts[1:]), label="Plugin snapshot")


def _plugin_record_path(store: RunnerStore, record: dict[str, Any]) -> Path:
    path = _plugin_snapshot_path(store, record)
    if path.is_symlink() or not path.is_dir():
        raise RunnerError("Installed plugin snapshot is missing.")
    return path


def _safe_remove_plugin_snapshot(store: RunnerStore, record: dict[str, Any]) -> None:
    path = _plugin_snapshot_path(store, record)
    if path.is_symlink():
        raise RunnerError("Refusing to remove a symbolic linked plugin snapshot.")
    if path.exists():
        if not path.is_dir():
            raise RunnerError("Installed plugin snapshot path is not a directory.")
        shutil.rmtree(path)
    parent = path.parent
    if (
        parent != store.home / "plugins"
        and parent.name == str(record.get("id"))
        and parent.is_dir()
        and not parent.is_symlink()
    ):
        try:
            parent.rmdir()
        except OSError:
            pass


def plugin_directory(store: RunnerStore, record: dict[str, Any]) -> Path:
    return _plugin_record_path(store, record)


def _detect_source(source: str) -> str:
    text = source.strip()
    if not text:
        raise RunnerError("Marketplace source is required (local path or git URL).")
    if text.startswith("https://") or text.startswith("ssh://") or text.startswith("git@"):
        return "git"
    try:
        path = Path(text).expanduser()
        is_path = path.is_absolute() or path.exists() or meaning_looks_like_path(text)
    except (RuntimeError, OSError, ValueError):
        is_path = True
    if is_path:
        return "path"
    raise RunnerError(
        "Marketplace source must be an existing local directory or an https/ssh git URL."
    )


def meaning_looks_like_path(text: str) -> bool:
    return text.startswith(".") or "/" in text or os.sep in text


def _terminate_subprocess(proc: subprocess.Popen[str]) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    except OSError:
        pass
    try:
        proc.communicate(timeout=1.0)
        return
    except (subprocess.TimeoutExpired, OSError, ValueError):
        pass
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        pass
    try:
        proc.communicate(timeout=1.0)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        pass


def _stage_marketplace_source(
    store: RunnerStore, source: str, kind: str, staging: Path, *, cancel_event: Any = None
) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise RunnerError("Marketplace refresh was cancelled.")
    if kind == "path":
        try:
            path = Path(source).expanduser()
            is_link = path.is_symlink()
            is_dir = path.is_dir()
        except (RuntimeError, OSError, ValueError) as exc:
            raise RunnerError(f"Marketplace source path is invalid: {exc}") from exc
        if is_link:
            raise RunnerError("Marketplace source path must not be a symbolic link.")
        if not is_dir:
            raise RunnerError(f"Marketplace source directory was not found: {path}")
        _safe_copy_tree(path, staging)
        _validate_tree_no_links(staging)
        if cancel_event is not None and cancel_event.is_set():
            raise RunnerError("Marketplace refresh was cancelled.")
        return
    # git clone into a clean temporary directory; no shell, no submodules, no prompt.
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    if "://" in source:
        scheme = source.split("://", 1)[0].lower()
        authority = source.split("://", 1)[1].split("/", 1)[0]
        if scheme in ("http", "https") and "@" in authority:
            raise RunnerError(
                "Do not put credentials in a marketplace URL; use a credential helper instead."
            )
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "true",
        "SSH_ASKPASS": "true",
        "SSH_ASKPASS_REQUIRE": "force",
        "GIT_SSH_COMMAND": "ssh -o BatchMode=yes",
    }
    raw = staging.with_name(staging.name + ".clone")
    if raw.exists():
        shutil.rmtree(raw, ignore_errors=True)
    if not staging.parent.exists():
        staging.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(staging.parent, 0o700)
    proc: subprocess.Popen[str] | None = None
    try:
        try:
            proc = subprocess.Popen(
                [
                    "git",
                    "clone",
                    "--depth",
                    "1",
                    "--no-recurse-submodules",
                    "--",
                    source,
                    str(raw),
                ],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=(os.name == "posix"),
            )
        except (OSError, ValueError) as exc:
            detail = _redact_source(str(exc))[:500]
            raise RunnerError(f"Could not fetch marketplace: {detail}") from exc
        deadline = time.monotonic() + 180.0
        stdout = stderr = ""
        while True:
            if cancel_event is not None and cancel_event.is_set():
                _terminate_subprocess(proc)
                raise RunnerError("Marketplace refresh was cancelled.")
            try:
                stdout, stderr = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() >= deadline:
                    _terminate_subprocess(proc)
                    raise RunnerError("Could not fetch marketplace: git clone timed out.") from None
        if proc.returncode != 0:
            detail = _redact_source((stderr or stdout or "git clone failed").strip()[-500:])
            detail = detail.replace(source, _redact_source(source))
            raise RunnerError(f"Could not fetch marketplace: {detail}")
        if cancel_event is not None and cancel_event.is_set():
            raise RunnerError("Marketplace refresh was cancelled.")
        git_dir = raw / ".git"
        if git_dir.is_symlink():
            raise RunnerError("Refusing symbolic link .git directory in marketplace clone.")
        if git_dir.is_dir():
            shutil.rmtree(git_dir)
        _validate_tree_no_links(raw)
        _safe_copy_tree(raw, staging)
        _validate_tree_no_links(staging)
        if cancel_event is not None and cancel_event.is_set():
            raise RunnerError("Marketplace refresh was cancelled.")
    except RunnerError:
        raise
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as exc:
        detail = _redact_source(str(exc))[:500]
        raise RunnerError(f"Could not fetch marketplace: {detail}") from exc
    finally:
        if proc is not None and proc.poll() is None:
            _terminate_subprocess(proc)
        if raw.exists():
            shutil.rmtree(raw, ignore_errors=True)
        if cancel_event is not None and cancel_event.is_set() and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _validate_new_marketplace_against_state(
    store: RunnerStore,
    state: dict[str, Any],
    name: str,
    spec: dict[str, Any],
    *,
    replace_existing: bool = False,
) -> None:
    existing_specs: list[tuple[str, set[str]]] = []
    official_spec = _official_spec_for_state(store, state)
    if official_spec is not None and not (
        replace_existing and name == OFFICIAL_MARKETPLACE_NAME
    ):
        existing_specs.append(
            (OFFICIAL_MARKETPLACE_NAME, {p["id"] for p in official_spec["plugins"]})
        )
    for rec in state.get("marketplaces", []):
        if not isinstance(rec, dict):
            continue
        rec_name = str(rec["name"])
        if rec_name == name and not replace_existing:
            raise RunnerError(f"A marketplace named '{name}' already exists.")
        if rec_name == name and replace_existing:
            continue
        other = _custom_marketplace_spec(store, rec)
        existing_specs.append((rec_name, {p["id"] for p in other["plugins"]}))
    new_ids = {p["id"] for p in spec["plugins"]}
    for other_name, other_ids in existing_specs:
        conflict = sorted(new_ids & other_ids)
        if conflict:
            raise RunnerError(
                f"Plugin id(s) already provided by '{other_name}': {', '.join(conflict)}."
            )
    for plugin in _active_plugins_locked(state):
        pid = str(plugin.get("id") or "")
        source_market = str(plugin.get("marketplace") or "")
        if pid in new_ids and source_market != name:
            raise RunnerError(
                f"Plugin id '{pid}' is installed from '{source_market}' and cannot be "
                f"claimed by marketplace '{name}'."
            )


def add_marketplace(
    store: RunnerStore, name: str, source: str
) -> dict[str, Any]:
    clean = str(name or "").strip().lower()
    if not _NAME_RE.match(clean) or clean in _RESERVED_MARKETPLACE_NAMES:
        raise RunnerError(
            "Marketplace name must be lowercase letters, numbers, ._- "
            "(official marketplace names are reserved)."
        )
    kind = _detect_source(source)
    if kind == "path":
        raw_path = Path(source).expanduser()
        if raw_path.is_symlink():
            raise RunnerError("Marketplace source path must not be a symbolic link.")
        if not raw_path.is_dir():
            raise RunnerError(f"Marketplace source directory was not found: {raw_path}")
        source = str(raw_path.resolve())
    # Copy/clone and validate outside the state lock so other runner operations stay responsive.
    staging = store.home / "marketplaces" / f".staging-{clean}-{secrets.token_hex(4)}"
    try:
        _stage_marketplace_source(store, source, kind, staging)
        spec = _validate_marketplace_root(staging, require_canonical_name=True)
        with store._file_lock():
            state = store._load_locked()
            if any(
                isinstance(r, dict) and str(r.get("name")) == clean
                for r in state.get("marketplaces", [])
            ):
                raise RunnerError(f"A marketplace named '{clean}' already exists.")
            _validate_new_marketplace_against_state(store, state, clean, spec)
            final = store.marketplace_cache(clean)
            if final.parent.is_symlink() or (store.home / "marketplaces").is_symlink():
                raise RunnerError("Refusing to use a symbolic link in the marketplaces folder.")
            final.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(final.parent, 0o700)
            if final.is_symlink():
                raise RunnerError("Refusing to replace a symbolic linked marketplace snapshot.")
            if final.exists():
                shutil.rmtree(final)
            os.replace(staging, final)
            now = _utc()
            rec = {
                "name": clean,
                "source": source.strip(),
                "kind": kind,
                "added_at": now,
                "updated_at": now,
            }
            state.setdefault("marketplaces", []).append(rec)
            try:
                store._save_locked(state)
            except BaseException:
                if final.is_dir() and not final.is_symlink():
                    shutil.rmtree(final, ignore_errors=True)
                raise
            return rec
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def update_marketplace(store: RunnerStore, name: str) -> dict[str, Any]:
    clean = str(name or "").strip().lower()
    if clean == OFFICIAL_MARKETPLACE_NAME:
        return refresh_official_marketplace(store)
    snapshot_state = store.load()
    existing = next(
        (
            r
            for r in snapshot_state.get("marketplaces", [])
            if isinstance(r, dict) and str(r.get("name")) == clean
        ),
        None,
    )
    if existing is None:
        raise RunnerError(f"Marketplace '{clean}' was not found.")
    kind = str(existing.get("kind") or "path")
    source = str(existing.get("source") or "")
    if kind == "path":
        raw_path = Path(source).expanduser()
        if raw_path.is_symlink():
            raise RunnerError("Marketplace source path must not be a symbolic link.")
        if not raw_path.is_dir():
            raise RunnerError(f"Marketplace source directory was not found: {raw_path}")
        source = str(raw_path.resolve())
    staging = store.home / "marketplaces" / f".update-{clean}-{secrets.token_hex(4)}"
    try:
        _stage_marketplace_source(store, source, kind, staging)
        spec = _validate_marketplace_root(staging, require_canonical_name=True)
        with store._file_lock():
            state = store._load_locked()
            rec = next(
                (
                    r
                    for r in state.get("marketplaces", [])
                    if isinstance(r, dict) and str(r.get("name")) == clean
                ),
                None,
            )
            if rec is None:
                raise RunnerError(f"Marketplace '{clean}' was not found.")
            if str(rec.get("kind") or "path") != kind or str(rec.get("source") or "") != str(
                existing.get("source") or ""
            ):
                raise RunnerError("Marketplace changed while updating; try again.")
            _validate_new_marketplace_against_state(
                store, state, clean, spec, replace_existing=True
            )
            final = store.marketplace_cache(clean)
            if final.parent.is_symlink() or (store.home / "marketplaces").is_symlink():
                raise RunnerError("Refusing to use a symbolic link in the marketplaces folder.")
            final.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(final.parent, 0o700)
            old = final.with_name(f".old-{secrets.token_hex(4)}")
            had_old = final.exists() and not final.is_symlink()
            if final.is_symlink():
                raise RunnerError("Refusing to replace a symbolic linked marketplace snapshot.")
            if had_old:
                os.replace(final, old)
            try:
                os.replace(staging, final)
            except BaseException:
                if old.exists():
                    os.replace(old, final)
                raise
            rec["updated_at"] = _utc()
            rec["source"] = source
            try:
                store._save_locked(state)
            except BaseException:
                if final.exists():
                    os.replace(final, staging)
                if old.exists():
                    os.replace(old, final)
                raise
            if old.exists():
                shutil.rmtree(old, ignore_errors=True)
            return rec
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _official_error(source: str, exc: object) -> str:
    detail = _redact_source(str(exc))
    if source:
        detail = detail.replace(source, _redact_source(source))
    return detail[:500]


def _migrate_conflicting_custom_names(
    store: RunnerStore, state: dict[str, Any]
) -> tuple[bool, list[tuple[Path, Path]]]:
    """Rename legacy custom marketplaces that used official-reserved names."""
    conflicts = {OFFICIAL_MARKETPLACE_NAME, OFFICIAL_CACHE_NAME}
    used = {
        str(r.get("name"))
        for r in state.get("marketplaces", [])
        if isinstance(r, dict)
    }
    changed = False
    renames: dict[str, str] = {}
    moves: list[tuple[Path, Path]] = []
    try:
        for rec in state.get("marketplaces", []):
            if not isinstance(rec, dict):
                continue
            old = str(rec.get("name") or "")
            if old not in conflicts:
                continue
            base = f"custom-{old}"[:48]
            new = base
            n = 2
            while new in used or new in conflicts or new in _RESERVED_MARKETPLACE_NAMES:
                new = f"{base}-{n}"[:56]
                n += 1
            old_root = store.marketplace_cache(old).parent
            new_root = store.marketplace_cache(new).parent
            if old_root.is_symlink() or new_root.is_symlink():
                raise RunnerError("Refusing to migrate a symbolic linked marketplace cache.")
            if new_root.exists() or new_root.is_symlink():
                raise RunnerError(f"Marketplace cache already exists for '{new}'.")
            if old_root.is_dir():
                new_root.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                os.replace(old_root, new_root)
                moves.append((old_root, new_root))
            rec["name"] = new
            used.add(new)
            renames[old] = new
            changed = True
        if renames:
            for bundle in state.get("plugins", {}).values():
                if not isinstance(bundle, dict):
                    continue
                for plugin in [bundle.get("active"), *bundle.get("history", [])]:
                    if not isinstance(plugin, dict) or plugin.get("official") is True:
                        continue
                    old_market = str(plugin.get("marketplace") or "")
                    if old_market in renames:
                        plugin["marketplace"] = renames[old_market]
    except BaseException:
        for old_root, new_root in reversed(moves):
            try:
                if new_root.exists():
                    os.replace(new_root, old_root)
            except OSError:
                pass
        raise
    return changed, moves



def ensure_official_marketplace(store: RunnerStore) -> dict[str, Any]:
    """Register the configured official marketplace without touching the network."""
    source, trusted = official_marketplace_config()
    try:
        kind = _detect_source(source)
    except RunnerError:
        # Keep startup usable with a malformed override; refresh records the sanitized error.
        kind = (
            "git"
            if source.startswith(("https://", "ssh://", "git@"))
            else "path"
        )
    with store._file_lock():
        state = store._load_locked()
        moved: list[tuple[Path, Path]] = []
        try:
            changed, migrations = _migrate_conflicting_custom_names(store, state)
            moved.extend(migrations)
            rec = state.get("official_marketplace")
            now = _utc()
            if not isinstance(rec, dict):
                rec = {
                    "source": source,
                    "kind": kind,
                    "trusted": trusted,
                    "status": "pending",
                    "error": None,
                    "added_at": now,
                    "updated_at": None,
                }
                state["official_marketplace"] = rec
                changed = True
            elif (
                rec.get("source") != source
                or rec.get("kind") != kind
                or bool(rec.get("trusted")) != trusted
            ):
                # Never expose cached content from a different official source/trust setting.
                rec.update(
                    {
                        "source": source,
                        "kind": kind,
                        "trusted": trusted,
                        "status": "pending",
                        "error": None,
                        "updated_at": None,
                    }
                )
                changed = True
            elif rec.get("status") == "ready":
                try:
                    _validate_marketplace_root(
                        store.official_cache(), require_canonical_name=True
                    )
                except (RunnerError, OSError) as exc:
                    rec["status"] = "error"
                    rec["error"] = _official_error(source, exc)
                    changed = True
            if changed:
                store._save_locked(state)
            return dict(rec)
        except BaseException:
            for old_root, new_root in reversed(moved):
                try:
                    if new_root.exists():
                        os.replace(new_root, old_root)
                except OSError:
                    pass
            raise


def _record_official_refresh_failure(
    store: RunnerStore,
    *,
    source: str,
    kind: str,
    trusted: bool,
    error: str,
) -> None:
    with store._file_lock():
        state = store._load_locked()
        rec = state.get("official_marketplace")
        if not (
            isinstance(rec, dict)
            and rec.get("source") == source
            and rec.get("kind") == kind
            and bool(rec.get("trusted")) == trusted
        ):
            return
        keep_ready = rec.get("status") == "ready"
        if keep_ready:
            try:
                _validate_marketplace_root(
                    store.official_cache(), require_canonical_name=True
                )
            except (RunnerError, OSError):
                keep_ready = False
        rec["status"] = "ready" if keep_ready else "error"
        rec["error"] = error
        try:
            store._save_locked(state)
        except OSError:
            pass


def refresh_official_marketplace(
    store: RunnerStore, *, cancel_event: Any = None
) -> dict[str, Any]:
    """Fetch/update the official marketplace outside the state lock; preserve last valid cache."""
    snapshot = ensure_official_marketplace(store)
    source = str(snapshot["source"])
    kind = str(snapshot["kind"])
    trusted = bool(snapshot["trusted"])
    staging = store.home / "marketplaces" / f".official-{secrets.token_hex(4)}"
    try:
        try:
            _stage_marketplace_source(store, source, kind, staging, cancel_event=cancel_event)
            spec = _validate_marketplace_root(staging, require_canonical_name=True)
        except (RunnerError, OSError) as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise RunnerError("Marketplace refresh was cancelled.") from exc
            error = _official_error(source, exc)
            _record_official_refresh_failure(
                store, source=source, kind=kind, trusted=trusted, error=error
            )
            raise RunnerError(error) from exc

        try:
            with store._file_lock():
                state = store._load_locked()
                rec = state.get("official_marketplace")
                if (
                    not isinstance(rec, dict)
                    or rec.get("source") != source
                    or rec.get("kind") != kind
                    or bool(rec.get("trusted")) != trusted
                ):
                    raise RunnerError(
                        "Official marketplace configuration changed while refreshing; try again."
                    )
                _validate_new_marketplace_against_state(
                    store, state, OFFICIAL_MARKETPLACE_NAME, spec, replace_existing=True
                )
                final = store.official_cache()
                if final.parent.is_symlink() or (store.home / "official-marketplace").is_symlink():
                    raise RunnerError(
                        "Refusing to use a symbolic link in the official marketplace folder."
                    )
                final.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                os.chmod(final.parent, 0o700)
                if final.is_symlink():
                    raise RunnerError(
                        "Refusing to replace a symbolic linked marketplace snapshot."
                    )
                old = final.with_name(f".old-{secrets.token_hex(4)}")
                had_old = final.exists() and not final.is_symlink()
                if had_old:
                    os.replace(final, old)
                try:
                    os.replace(staging, final)
                except BaseException:
                    if old.exists():
                        os.replace(old, final)
                    raise
                now = _utc()
                rec["status"] = "ready"
                rec["error"] = None
                rec["updated_at"] = now
                try:
                    store._save_locked(state)
                except BaseException:
                    if final.exists():
                        os.replace(final, staging)
                    if old.exists():
                        os.replace(old, final)
                    raise
                if old.exists():
                    shutil.rmtree(old, ignore_errors=True)
                return {**rec, "name": OFFICIAL_MARKETPLACE_NAME}
        except (RunnerError, OSError) as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise RunnerError("Marketplace refresh was cancelled.") from exc
            error = _official_error(source, exc)
            _record_official_refresh_failure(
                store, source=source, kind=kind, trusted=trusted, error=error
            )
            raise RunnerError(error) from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def remove_marketplace(store: RunnerStore, name: str) -> None:
    clean = str(name or "").strip().lower()
    if clean == OFFICIAL_MARKETPLACE_NAME:
        raise RunnerError("The official marketplace cannot be removed; refresh it instead.")
    with store._file_lock():
        state = store._load_locked()
        rec = next(
            (
                r
                for r in state.get("marketplaces", [])
                if isinstance(r, dict) and str(r.get("name")) == clean
            ),
            None,
        )
        if rec is None:
            raise RunnerError(f"Marketplace '{clean}' was not found.")
        installed = [
            p for p in _active_plugins_locked(state) if p.get("marketplace") == clean
        ]
        if installed:
            ids = ", ".join(str(p.get("id")) for p in installed)
            raise RunnerError(
                f"Uninstall plugins from '{clean}' before removing it: {ids}."
            )
        state["marketplaces"] = [
            r for r in state.get("marketplaces", []) if r is not rec
        ]
        store._save_locked(state)
        target = _safe_path_under(
            store.home / "marketplaces", [clean], label="Marketplace cache"
        )
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target, ignore_errors=True)


def _find_plugin_source(
    store: RunnerStore, state: dict[str, Any], plugin_id: str, marketplace: str | None
) -> dict[str, Any]:
    matches = []
    for market in _all_marketplaces_locked(store, state):
        if market.get("spec") is None:
            continue
        if marketplace and market["name"] != marketplace.strip().lower():
            continue
        for plugin in market["spec"]["plugins"]:
            if plugin["id"] == plugin_id:
                matches.append((market, plugin))
    if not matches:
        raise RunnerError(f"Plugin '{plugin_id}' was not found in the configured marketplaces.")
    if len(matches) > 1:
        names = ", ".join(m["name"] for m, _ in matches)
        raise RunnerError(
            f"Plugin '{plugin_id}' is available from several marketplaces ({names}); pass --marketplace."
        )
    market, plugin = matches[0]
    plugin = dict(plugin)
    plugin["marketplace"] = market["name"]
    plugin["marketplace_source"] = str(market.get("source") or "")
    plugin["official"] = bool(market.get("official"))
    plugin["trusted"] = bool(market.get("trusted"))
    return plugin


def _parse_manifest(text: str, *, label: str) -> dict[str, Any]:
    try:
        parsed = tomllib.loads(text)
    except (ValueError, tomllib.TOMLDecodeError) as exc:
        raise RunnerError(f"{label} manifest is invalid TOML: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RunnerError(f"{label} manifest must be a TOML table.")
    return parsed


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def manifest_compatibility_info(manifest_toml: str, *, label: str = "Plugin") -> dict[str, Any]:
    """Parse manifest compatibility fields using the same canonical hash as Chavanni."""
    parsed = _parse_manifest(manifest_toml, label=label)
    contract = str(parsed.get("contract") or "chavanni/1").strip()
    requires_raw = parsed.get("requires")
    if requires_raw is None:
        requires: list[str] = []
    elif isinstance(requires_raw, list) and all(
        isinstance(item, str) and item.strip() for item in requires_raw
    ):
        requires = list(dict.fromkeys(item.strip() for item in requires_raw))
    else:
        raise RunnerError(
            f"{label} manifest requires must be a list of feature names."
        )
    hash_input = {key: value for key, value in parsed.items() if key != "version"}
    digest = hashlib.sha256(_canonical_json(hash_input).encode("utf-8")).hexdigest()
    return {
        "contract": contract,
        "requires": requires,
        "scopes": sorted(_scope_tokens(parsed.get("scopes"))),
        "manifest_sha256": digest,
        "manifest_toml": manifest_toml,
    }


def _read_snapshot_manifest_toml(store: RunnerStore, record: dict[str, Any]) -> str:
    snapshot = _plugin_record_path(store, record)
    manifest_name = str(record.get("manifest_path") or "chavanni-extension.toml")
    path = snapshot / manifest_name
    if path.is_symlink() or not path.is_file():
        raise RunnerError("Installed plugin manifest is missing.")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise RunnerError(f"Could not read installed plugin manifest: {exc}") from exc


def _snapshot_manifest_meta(
    store: RunnerStore, record: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    snapshot = _plugin_record_path(store, record)
    manifest_name = str(record.get("manifest_path") or "chavanni-extension.toml")
    manifest_path = snapshot / manifest_name
    runner_path = snapshot / "runner.json"
    for path in (manifest_path, runner_path):
        if path.is_symlink() or not path.is_file():
            raise RunnerError("Installed plugin metadata is missing.")
    try:
        manifest = _parse_manifest(
            manifest_path.read_text(encoding="utf-8"), label=f"Installed plugin '{record.get('id')}'"
        )
        runner = json.loads(runner_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        raise RunnerError(f"Could not read installed plugin metadata: {exc}") from exc
    if not isinstance(runner, dict):
        raise RunnerError("Installed plugin runner.json must be an object.")
    return manifest, runner


def _scope_tokens(raw: object) -> set[str]:
    """Normalize manifest scopes with the same aliases as core manifest_scopes()."""
    tokens: set[str] = set()
    if isinstance(raw, dict):
        for kind in ("read", "propose", "submit", "publish"):
            values = raw.get(kind, []) or []
            items = [values] if isinstance(values, str) else values
            if not isinstance(items, list):
                continue
            prefix = f"{kind}:"
            for value in items:
                text = str(value).strip().lower()
                if not text:
                    continue
                if not text.startswith(prefix):
                    text = prefix + text
                if text in (
                    "publish:holding_note",
                    "publish:cards",
                    "publish:card",
                    "publish:note",
                ):
                    text = "publish:reports"
                tokens.add(text)
    elif isinstance(raw, list):
        for value in raw:
            tokens.add(str(value).strip().lower())
    return tokens


def _setting_type(spec: object) -> str:
    if isinstance(spec, dict):
        return str(spec.get("type") or "string").strip().lower()
    return "string"


def _manifest_diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    old_scopes = _scope_tokens(old.get("scopes"))
    new_scopes = _scope_tokens(new.get("scopes"))
    old_settings = old.get("settings") if isinstance(old.get("settings"), dict) else {}
    new_settings = new.get("settings") if isinstance(new.get("settings"), dict) else {}
    old_setting_keys = set(old_settings)
    new_setting_keys = set(new_settings)
    settings_common = old_setting_keys & new_setting_keys
    settings_type_changed = sorted(
        key
        for key in settings_common
        if _setting_type(old_settings[key]) != _setting_type(new_settings[key])
    )
    settings_changed = sorted(
        key
        for key in settings_common
        if key not in settings_type_changed
        and _canonical_json(old_settings[key]) != _canonical_json(new_settings[key])
    )
    old_actions = {
        str(item.get("id")): item
        for item in (old.get("actions") or [])
        if isinstance(item, dict) and item.get("id")
    }
    new_actions = {
        str(item.get("id")): item
        for item in (new.get("actions") or [])
        if isinstance(item, dict) and item.get("id")
    }
    old_limits = old.get("limits") if isinstance(old.get("limits"), dict) else {}
    new_limits = new.get("limits") if isinstance(new.get("limits"), dict) else {}
    limits_changed = sorted(
        key
        for key in set(old_limits) | set(new_limits)
        if _canonical_json(old_limits.get(key)) != _canonical_json(new_limits.get(key))
    )
    old_requires = {str(x) for x in (old.get("requires") or [])}
    new_requires = {str(x) for x in (new.get("requires") or [])}
    ignored = {"id", "version", "contract", "scopes", "settings", "actions", "limits", "requires"}
    other_changed = sorted(
        key
        for key in (set(old) | set(new)) - ignored
        if _canonical_json(old.get(key)) != _canonical_json(new.get(key))
    )
    return {
        "contract": {
            "from": old.get("contract"),
            "to": new.get("contract"),
        }
        if old.get("contract") != new.get("contract")
        else None,
        "requires": {
            "added": sorted(new_requires - old_requires),
            "removed": sorted(old_requires - new_requires),
        },
        "scopes": {
            "added": sorted(new_scopes - old_scopes),
            "removed": sorted(old_scopes - new_scopes),
        },
        "settings": {
            "added": sorted(new_setting_keys - old_setting_keys),
            "removed": sorted(old_setting_keys - new_setting_keys),
            "type_changed": settings_type_changed,
            "changed": settings_changed,
        },
        "actions": {
            "added": sorted(set(new_actions) - set(old_actions)),
            "removed": sorted(set(old_actions) - set(new_actions)),
            "changed": sorted(
                key
                for key in set(old_actions) & set(new_actions)
                if _canonical_json(old_actions[key]) != _canonical_json(new_actions[key])
            ),
        },
        "limits": {"changed": limits_changed},
        "other_changed": other_changed,
    }



def _runner_diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    old_env = {str(x) for x in (old.get("env") or []) if isinstance(x, str)}
    new_env = {str(x) for x in (new.get("env") or []) if isinstance(x, str)}
    ignored = {"schema", "mode", "command", "env", "usage"}
    other_changed = sorted(
        key
        for key in (set(old) | set(new)) - ignored
        if _canonical_json(old.get(key)) != _canonical_json(new.get(key))
    )
    return {
        "schema": {"from": old.get("schema"), "to": new.get("schema")}
        if old.get("schema") != new.get("schema")
        else None,
        "mode": {"from": old.get("mode"), "to": new.get("mode")}
        if old.get("mode") != new.get("mode")
        else None,
        "command": {"from": old.get("command"), "to": new.get("command")}
        if old.get("command") != new.get("command")
        else None,
        "env": {
            "added": sorted(new_env - old_env),
            "removed": sorted(old_env - new_env),
        },
        "usage": {"from": old.get("usage"), "to": new.get("usage")}
        if old.get("usage") != new.get("usage")
        else None,
        "other_changed": other_changed,
    }



def plugin_update_preview(
    store: RunnerStore,
    plugin_id: str,
    *,
    marketplace: str | None = None,
) -> dict[str, Any]:
    """Return a read-only preview of installing or upgrading a plugin snapshot."""
    with store._file_lock():
        state = store._load_locked()
        latest = _find_plugin_source(store, state, plugin_id, marketplace)
        bundle = state.get("plugins", {}).get(plugin_id)
        existing = (
            bundle.get("active")
            if isinstance(bundle, dict) and isinstance(bundle.get("active"), dict)
            else None
        )
        old_manifest: dict[str, Any] | None = None
        old_runner: dict[str, Any] | None = None
        if existing is not None:
            old_manifest, old_runner = _snapshot_manifest_meta(store, existing)
        new_manifest = _parse_manifest(
            str(latest.get("manifest_toml") or ""), label=f"Plugin '{plugin_id}'"
        )
        new_runner_raw = latest.get("runner_meta")
        new_runner = dict(new_runner_raw) if isinstance(new_runner_raw, dict) else {}
        old_manifest_cmp = (
            {k: v for k, v in old_manifest.items() if k != "version"}
            if old_manifest is not None
            else None
        )
        new_manifest_cmp = {k: v for k, v in new_manifest.items() if k != "version"}
        manifest_changed = bool(
            old_manifest is not None
            and _canonical_json(old_manifest_cmp) != _canonical_json(new_manifest_cmp)
        )
        manifest_diff = (
            _manifest_diff(old_manifest, new_manifest)
            if old_manifest is not None
            else None
        )
        runner_changed = bool(
            old_runner is not None
            and _canonical_json(old_runner) != _canonical_json(new_runner)
        )
        runner_diff_data = (
            _runner_diff(old_runner, new_runner) if old_runner is not None else None
        )
        instances = [
            i
            for i in state.get("instances", [])
            if isinstance(i, dict) and i.get("plugin_id") == plugin_id
        ]
        target_mode = str(latest.get("mode") or "")
        old_mode = str(existing.get("mode") or "") if existing else ""
        mode_changed = bool(existing and old_mode != target_mode)
        mode_change_blocked = bool(mode_changed and instances)
        blocked_reason = (
            f"Plugin mode cannot change from {old_mode} to {target_mode} while "
            "extensions use it. Remove those extensions first."
            if mode_change_blocked
            else None
        )
        affected = (
            [
                str(i.get("id"))
                for i in instances
                if target_mode == "service"
                and old_mode == "service"
                and str(i.get("desired_state") or "stopped") == "running"
            ]
            if not mode_change_blocked
            else []
        )
        old_source = str(existing.get("marketplace_source") or "") if existing else ""
        new_source = str(latest.get("marketplace_source") or "")
        old_trusted = bool(existing.get("trusted")) if existing else False
        old_official = bool(existing.get("official")) if existing else False
        new_trusted = bool(latest.get("trusted"))
        new_official = bool(latest.get("official"))
        source_changed = bool(
            existing
            and (
                existing.get("marketplace") != latest.get("marketplace")
                or (old_source and old_source != new_source)
            )
        )
        version_changed = bool(
            existing
            and (
                str(existing.get("version")) != str(latest.get("version"))
                or str(existing.get("digest")) != str(latest.get("digest"))
            )
        )
        installed_matches = _installed_matches_target(existing, latest)
        if installed_matches:
            affected = []
        return {
            "plugin_id": plugin_id,
            "current": (
                {
                    "version": existing.get("version"),
                    "digest": existing.get("digest"),
                    "marketplace": existing.get("marketplace"),
                    "marketplace_source": old_source,
                    "official": old_official,
                    "trusted": old_trusted,
                    "mode": old_mode,
                }
                if existing
                else None
            ),
            "target": {
                "version": latest.get("version"),
                "digest": latest.get("digest"),
                "marketplace": latest.get("marketplace"),
                "marketplace_source": new_source,
                "official": new_official,
                "trusted": new_trusted,
                "mode": target_mode,
                "name": latest.get("name"),
                "description": latest.get("description"),
            },
            "up_to_date": installed_matches,
            "version_changed": version_changed,
            "source_changed": source_changed,
            "trust_changed": bool(existing and old_trusted != new_trusted),
            "trust_downgrade": bool(
                existing
                and ((old_trusted and not new_trusted) or (old_official and not new_official))
            ),
            "trust_required": not new_trusted,
            "mode_changed": mode_changed,
            "blocked_reason": blocked_reason,
            "manifest": {
                "changed": manifest_changed,
                "version_only": bool(
                    existing
                    and not manifest_changed
                    and str(existing.get("version")) != str(latest.get("version"))
                ),
                "diff": manifest_diff,
            },
            "runner": {
                "changed": runner_changed,
                "diff": runner_diff_data,
            },
            "restart_required": bool(affected),
            "affected_instances": affected,
        }



def _instance_public_rows(state: dict[str, Any], plugin_id: str) -> list[dict[str, Any]]:
    return [
        {
            "id": str(item.get("id") or ""),
            "name": str(item.get("name") or item.get("id") or ""),
            "chavanni_url": str(item.get("chavanni_url") or ""),
            "extension_id": str(item.get("extension_id") or ""),
            "desired_state": str(item.get("desired_state") or "stopped"),
        }
        for item in state.get("instances", [])
        if isinstance(item, dict) and item.get("plugin_id") == plugin_id
    ]


def plugin_update_target_info(
    store: RunnerStore,
    plugin_id: str,
    *,
    marketplace: str | None = None,
    upgrade: bool = False,
    expected_digest: str | None = None,
    expected_marketplace: str | None = None,
    expected_source: str | None = None,
    expected_official: bool | None = None,
    expected_trusted: bool | None = None,
    expected_current_digest: str | None = None,
    expected_current_version: str | None = None,
    expected_current_marketplace: str | None = None,
    expected_current_source: str | None = None,
) -> dict[str, Any]:
    """Resolve and validate an update target without changing installed snapshots."""
    with store._file_lock():
        state = store._load_locked()
        target = _find_plugin_source(store, state, plugin_id, marketplace)
        _validate_expected_target(
            target,
            expected_digest=expected_digest,
            expected_marketplace=expected_marketplace,
            expected_source=expected_source,
            expected_official=expected_official,
            expected_trusted=expected_trusted,
        )
        bundle = state.get("plugins", {}).get(plugin_id)
        existing = (
            bundle["active"]
            if isinstance(bundle, dict) and isinstance(bundle.get("active"), dict)
            else None
        )
        _validate_expected_current(
            existing,
            expected_digest=expected_current_digest,
            expected_version=expected_current_version,
            expected_marketplace=expected_current_marketplace,
            expected_source=expected_current_source,
        )
        instances = _instance_public_rows(state, plugin_id)
        if existing and str(existing.get("mode")) != str(target["mode"]) and instances:
            raise RunnerError(
                f"Cannot change plugin '{plugin_id}' mode from {existing.get('mode')} "
                f"to {target['mode']} while extensions use it. Remove those extensions first."
            )
        if existing and not upgrade and not _installed_matches_target(existing, target):
            raise RunnerError(
                f"Plugin '{plugin_id}' is already installed at version {existing.get('version')}; "
                "use upgrade/reinstall to change the installed snapshot."
            )
        target_manifest = manifest_compatibility_info(
            str(target.get("manifest_toml") or ""), label=f"Plugin '{plugin_id}'"
        )
        current_manifest = (
            manifest_compatibility_info(
                _read_snapshot_manifest_toml(store, existing),
                label=f"Installed plugin '{plugin_id}'",
            )
            if existing
            else {"scopes": [], "requires": [], "manifest_sha256": "", "contract": ""}
        )
        return {
            "plugin_id": plugin_id,
            "up_to_date": bool(existing and _installed_matches_target(existing, target)),
            "target": {
                "id": plugin_id,
                "name": target["name"],
                "version": target["version"],
                "digest": target["digest"],
                "marketplace": target["marketplace"],
                "marketplace_source": str(target.get("marketplace_source") or ""),
                "official": bool(target["official"]),
                "trusted": bool(target["trusted"]),
                "mode": target["mode"],
                "contract": target_manifest["contract"],
                "requires": target_manifest["requires"],
                "scopes": target_manifest["scopes"],
                "manifest_sha256": target_manifest["manifest_sha256"],
                "manifest_toml": target_manifest["manifest_toml"],
            },
            "current": (
                {
                    "version": existing.get("version"),
                    "digest": existing.get("digest"),
                    "marketplace": existing.get("marketplace"),
                    "marketplace_source": str(existing.get("marketplace_source") or ""),
                    "official": bool(existing.get("official")),
                    "trusted": bool(existing.get("trusted")),
                    "mode": existing.get("mode"),
                    "contract": current_manifest["contract"],
                    "requires": current_manifest["requires"],
                    "scopes": current_manifest["scopes"],
                    "manifest_sha256": current_manifest["manifest_sha256"],
                }
                if existing
                else None
            ),
            "instances": instances,
        }


def get_pending_update(store: RunnerStore, plugin_id: str) -> dict[str, Any] | None:
    with store._file_lock():
        state = store._load_locked()
        item = state.get("pending_updates", {}).get(plugin_id)
        return dict(item) if isinstance(item, dict) else None


def stage_pending_update(
    store: RunnerStore,
    plugin_id: str,
    info: dict[str, Any],
    report: dict[str, Any],
) -> dict[str, Any]:
    target = info["target"]
    pending = {
        "plugin_id": plugin_id,
        "reason": str(report.get("status") or "needs_manifest"),
        "target": {
            "version": target.get("version"),
            "digest": target.get("digest"),
            "marketplace": target.get("marketplace"),
            "marketplace_source": target.get("marketplace_source") or "",
            "official": bool(target.get("official")),
            "trusted": bool(target.get("trusted")),
            "mode": target.get("mode"),
            "contract": target.get("contract"),
            "requires": list(target.get("requires") or []),
            "scopes": list(target.get("scopes") or []),
            "manifest_sha256": target.get("manifest_sha256"),
        },
        "target_manifest_toml": str(target.get("manifest_toml") or ""),
        "current": {
            "digest": (info.get("current") or {}).get("digest") or "",
            "version": (info.get("current") or {}).get("version") or "",
            "marketplace": (info.get("current") or {}).get("marketplace") or "",
            "marketplace_source": (info.get("current") or {}).get("marketplace_source") or "",
        },
        "compatibility": report,
        "staged_at": _utc(),
    }
    with store._file_lock():
        state = store._load_locked()
        state.setdefault("pending_updates", {})[plugin_id] = pending
        store._save_locked(state)
    return pending


def clear_pending_update(store: RunnerStore, plugin_id: str) -> bool:
    with store._file_lock():
        state = store._load_locked()
        pending = state.setdefault("pending_updates", {})
        if plugin_id not in pending:
            return False
        pending.pop(plugin_id, None)
        store._save_locked(state)
        return True


def _new_plugin_record(plugin: dict[str, Any], rel: str, digest: str) -> dict[str, Any]:
    return {
        "id": str(plugin["id"]),
        "name": plugin["name"],
        "version": plugin["version"],
        "description": plugin["description"],
        "marketplace": plugin["marketplace"],
        "marketplace_source": str(plugin.get("marketplace_source") or ""),
        "digest": digest,
        "path": rel,
        "mode": plugin["mode"],
        "command": plugin["command"],
        "env": plugin["env"],
        "usage": plugin["usage"],
        "manifest_path": "chavanni-extension.toml",
        "installed_at": _utc(),
        "activated_at": _utc(),
        "activation_status": "pending",
        "activation_error": None,
        "official": bool(plugin["official"]),
        "trusted": bool(plugin["trusted"]),
    }


def _validate_expected_target(
    plugin: dict[str, Any],
    *,
    expected_digest: str | None,
    expected_marketplace: str | None,
    expected_source: str | None,
    expected_official: bool | None,
    expected_trusted: bool | None,
) -> None:
    checks = (
        expected_digest is not None
        and str(plugin.get("digest") or "") != expected_digest,
        expected_marketplace is not None
        and str(plugin.get("marketplace") or "") != expected_marketplace,
        expected_source is not None
        and str(plugin.get("marketplace_source") or "") != expected_source,
        expected_official is not None
        and bool(plugin.get("official")) != expected_official,
        expected_trusted is not None
        and bool(plugin.get("trusted")) != expected_trusted,
    )
    if any(checks):
        raise RunnerError(
            "The plugin update changed since the preview. Review the update preview again."
        )


def _validate_expected_current(
    existing: dict[str, Any] | None,
    *,
    expected_digest: str | None,
    expected_version: str | None,
    expected_marketplace: str | None,
    expected_source: str | None,
) -> None:
    if all(
        value is None
        for value in (expected_digest, expected_version, expected_marketplace, expected_source)
    ):
        return
    actual = existing or {}
    checks = (
        expected_digest is not None
        and str(actual.get("digest") or "") != expected_digest,
        expected_version is not None
        and str(actual.get("version") or "") != expected_version,
        expected_marketplace is not None
        and str(actual.get("marketplace") or "") != expected_marketplace,
        expected_source is not None
        and str(actual.get("marketplace_source") or "") != expected_source,
    )
    if any(checks):
        raise RunnerError(
            "The installed plugin changed since the preview. Review the update preview again."
        )


def install_plugin_with_result(
    store: RunnerStore,
    plugin_id: str,
    *,
    marketplace: str | None = None,
    trust_external: bool = False,
    upgrade: bool = False,
    expected_digest: str | None = None,
    expected_marketplace: str | None = None,
    expected_source: str | None = None,
    expected_official: bool | None = None,
    expected_trusted: bool | None = None,
    expected_current_digest: str | None = None,
    expected_current_version: str | None = None,
    expected_current_marketplace: str | None = None,
    expected_current_source: str | None = None,
) -> tuple[dict[str, Any], bool]:
    with store._file_lock():
        state = store._load_locked()
        plugin = _find_plugin_source(store, state, plugin_id, marketplace)
        _validate_expected_target(
            plugin,
            expected_digest=expected_digest,
            expected_marketplace=expected_marketplace,
            expected_source=expected_source,
            expected_official=expected_official,
            expected_trusted=expected_trusted,
        )
        if not plugin["trusted"] and not trust_external:
            raise RunnerError(
                f"Plugin '{plugin_id}' comes from untrusted marketplace '{plugin['marketplace']}' "
                "and executes third-party code. Confirm trust (--trust / UI confirmation) to install."
            )
        bundle = state.get("plugins", {}).get(plugin_id)
        existing = (
            bundle["active"]
            if isinstance(bundle, dict) and isinstance(bundle.get("active"), dict)
            else None
        )
        _validate_expected_current(
            existing,
            expected_digest=expected_current_digest,
            expected_version=expected_current_version,
            expected_marketplace=expected_current_marketplace,
            expected_source=expected_current_source,
        )
        instances = [
            i
            for i in state.get("instances", [])
            if isinstance(i, dict) and i.get("plugin_id") == plugin_id
        ]
        if existing and str(existing.get("mode")) != str(plugin["mode"]) and instances:
            raise RunnerError(
                f"Cannot change plugin '{plugin_id}' mode from {existing.get('mode')} "
                f"to {plugin['mode']} while extensions use it. Remove those extensions first."
            )
        if existing and _installed_matches_target(existing, plugin):
            return dict(existing), False
        if existing and not upgrade:
            raise RunnerError(
                f"Plugin '{plugin_id}' is already installed at version {existing.get('version')}; "
                "use upgrade/reinstall to change the installed snapshot."
            )
        plugins_root = store.home / "plugins"
        plugin_parent = plugins_root / plugin_id
        if plugin_parent.is_symlink():
            raise RunnerError("Refusing to use a symbolic link in the plugins folder.")
        plugin_parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        staging = plugin_parent / f".staging-{secrets.token_hex(4)}"
        try:
            _safe_copy_tree(plugin["path"], staging)
            copied = _validate_plugin_folder(
                staging.parent,
                {
                    "id": plugin_id,
                    "name": plugin["name"],
                    "version": plugin["version"],
                    "description": plugin["description"],
                    "path": staging.name,
                },
            )
            if copied["digest"] != plugin["digest"]:
                raise RunnerError("Plugin snapshot changed while installing; marketplace may need update.")
            final = store.plugin_dir(plugin_id, plugin["version"], copied["digest"])
            if final.parent.is_symlink():
                raise RunnerError("Refusing to use a symbolic link in the plugins folder.")
            final.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            final_existed = final.exists()
            created_final = False
            if final_existed:
                if final.is_symlink() or not final.is_dir():
                    raise RunnerError("Refusing to replace an unsafe plugin snapshot path.")
                _verify_snapshot_contents(
                    final, copied["digest"], label="Installed plugin snapshot"
                )
                shutil.rmtree(staging, ignore_errors=True)
            else:
                os.replace(staging, final)
                created_final = True
            rel = final.relative_to(store.home).as_posix()
            record = _new_plugin_record(plugin, rel, copied["digest"])
            if existing is None:
                record["activation_status"] = "active"
            history = (
                [dict(x) for x in bundle.get("history", []) if isinstance(x, dict)]
                if isinstance(bundle, dict)
                else []
            )
            history = [
                entry for entry in history if str(entry.get("path") or "") != rel
            ]
            if existing and str(existing.get("path") or "") != rel:
                old_path = str(existing.get("path") or "")
                history = [
                    entry
                    for entry in history
                    if str(entry.get("path") or "") != old_path
                ]
                history.append(dict(existing))
            state.setdefault("plugins", {})[plugin_id] = {
                "active": record,
                "history": history,
            }
            state.setdefault("pending_updates", {}).pop(plugin_id, None)
            try:
                store._save_locked(state)
            except BaseException:
                # _atomic_write may raise after os.replace committed the new state.
                # Inspect persisted state and preserve the snapshot whenever reference is uncertain.
                persisted_refs_rel = True
                try:
                    persisted = store._load_locked()
                    persisted_bundle = persisted.get("plugins", {}).get(plugin_id)
                    if isinstance(persisted_bundle, dict):
                        refs = [
                            str(entry.get("path") or "")
                            for entry in [
                                persisted_bundle.get("active"),
                                *persisted_bundle.get("history", []),
                            ]
                            if isinstance(entry, dict)
                        ]
                        persisted_refs_rel = rel in refs
                    else:
                        persisted_refs_rel = False
                except Exception:  # noqa: BLE001
                    persisted_refs_rel = True
                if created_final and not persisted_refs_rel:
                    if final.is_dir() and not final.is_symlink():
                        shutil.rmtree(final, ignore_errors=True)
                    try:
                        final.parent.rmdir()
                    except OSError:
                        pass
                raise
            return record, True
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)


def install_plugin(
    store: RunnerStore,
    plugin_id: str,
    *,
    marketplace: str | None = None,
    trust_external: bool = False,
    upgrade: bool = False,
    expected_digest: str | None = None,
    expected_marketplace: str | None = None,
    expected_source: str | None = None,
    expected_official: bool | None = None,
    expected_trusted: bool | None = None,
    expected_current_digest: str | None = None,
    expected_current_version: str | None = None,
    expected_current_marketplace: str | None = None,
    expected_current_source: str | None = None,
) -> dict[str, Any]:
    record, _ = install_plugin_with_result(
        store,
        plugin_id,
        marketplace=marketplace,
        trust_external=trust_external,
        upgrade=upgrade,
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
    return record


def finalize_plugin_activation(
    store: RunnerStore,
    plugin_id: str,
    *,
    error: str | None = None,
    expected_digest: str | None = None,
    expected_path: str | None = None,
    compatibility: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Mark an update/rollback activation result and prune old snapshots on success."""
    with store._file_lock():
        state = store._load_locked()
        bundle = state.get("plugins", {}).get(plugin_id)
        if not isinstance(bundle, dict) or not isinstance(bundle.get("active"), dict):
            raise RunnerError(f"Plugin '{plugin_id}' is not installed.")
        active = dict(bundle["active"])
        if expected_digest is not None and (
            str(active.get("digest") or "") != expected_digest
            or (
                expected_path is not None
                and str(active.get("path") or "") != expected_path
            )
        ):
            raise RunnerError(
                "Plugin activation changed before it could be finalized; retry the update."
            )
        history = list(bundle.get("history", []))
        if compatibility is not None:
            active["compatibility"] = dict(compatibility)
        if error:
            active["activation_status"] = "failed"
            active["activation_error"] = str(error)[:500]
            state["plugins"][plugin_id] = {"active": active, "history": history}
            store._save_locked(state)
            return active
        active["activation_status"] = "ok"
        active["activation_error"] = None
        active["activated_at"] = _utc()
        prune: list[dict[str, Any]] = []
        while len(history) > PLUGIN_SNAPSHOT_HISTORY_LIMIT:
            prune.append(history.pop(0))
        state["plugins"][plugin_id] = {"active": active, "history": history}
        store._save_locked(state)
        protected = {
            str(rec.get("path") or "")
            for rec in [active, *history]
            if isinstance(rec, dict)
        }
        removed: set[str] = set()
        for old in prune:
            rel = str(old.get("path") or "")
            if not rel or rel in protected or rel in removed:
                continue
            removed.add(rel)
            try:
                _safe_remove_plugin_snapshot(store, old)
            except (OSError, RunnerError):
                pass
        return active


def _rollback_target_locked(
    store: RunnerStore,
    state: dict[str, Any],
    plugin_id: str,
    to: str | None,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    bundle = state.get("plugins", {}).get(plugin_id)
    if not isinstance(bundle, dict) or not isinstance(bundle.get("active"), dict):
        raise RunnerError(f"Plugin '{plugin_id}' is not installed.")
    active = bundle["active"]
    history = [dict(x) for x in bundle.get("history", []) if isinstance(x, dict)]
    if not history:
        raise RunnerError(
            f"Plugin '{plugin_id}' has no previous snapshot to roll back to."
        )
    target: dict[str, Any] | None = None
    if to is None or not str(to).strip():
        target = history[-1]
    else:
        wanted = str(to).strip()
        if str(active.get("version")) == wanted or str(active.get("digest")) == wanted:
            raise RunnerError("That snapshot is already active.")
        matches = [
            rec
            for rec in history
            if str(rec.get("version")) == wanted or str(rec.get("digest")) == wanted
        ]
        if not matches and len(wanted) >= 7:
            matches = [
                rec
                for rec in history
                if str(rec.get("digest") or "").startswith(wanted)
            ]
        if not matches:
            raise RunnerError(
                f"No previous snapshot of '{plugin_id}' matches '{wanted}'."
            )
        unique = {
            (str(rec.get("digest") or ""), str(rec.get("path") or "")): rec
            for rec in matches
        }
        if len(unique) > 1:
            raise RunnerError(
                f"Several previous snapshots of '{plugin_id}' match '{wanted}'; pass a digest."
            )
        target = next(iter(unique.values()))
    if str(target.get("digest")) == str(active.get("digest")) and str(
        target.get("path")
    ) == str(active.get("path")):
        raise RunnerError("That snapshot is already active.")
    instances = [
        i
        for i in state.get("instances", [])
        if isinstance(i, dict) and i.get("plugin_id") == plugin_id
    ]
    if str(target.get("mode")) != str(active.get("mode")) and instances:
        raise RunnerError(
            f"Cannot change plugin '{plugin_id}' mode from {active.get('mode')} "
            f"to {target.get('mode')} while extensions use it. Remove those extensions first."
        )
    target_path = _plugin_record_path(store, target)
    _verify_snapshot_contents(
        target_path,
        str(target.get("digest") or ""),
        label="Retained plugin snapshot",
    )
    return active, history, target


def rollback_plugin(
    store: RunnerStore, plugin_id: str, *, to: str | None = None
) -> dict[str, Any]:
    with store._file_lock():
        state = store._load_locked()
        active, history, target = _rollback_target_locked(store, state, plugin_id, to)
        target_rel = str(target.get("path") or "")
        remaining = []
        seen_paths = {target_rel}
        for rec in history:
            if rec is target:
                continue
            rel = str(rec.get("path") or "")
            if rel in seen_paths:
                continue
            seen_paths.add(rel)
            remaining.append(rec)
        active_rel = str(active.get("path") or "")
        if active_rel not in seen_paths:
            remaining.append(dict(active))
        new_active = dict(target)
        new_active["activated_at"] = _utc()
        new_active["activation_status"] = "pending"
        new_active["activation_error"] = None
        state["plugins"][plugin_id] = {"active": new_active, "history": remaining}
        state.setdefault("pending_updates", {}).pop(plugin_id, None)
        store._save_locked(state)
        return new_active


def rollback_target_info(
    store: RunnerStore, plugin_id: str, *, to: str | None = None
) -> dict[str, Any]:
    with store._file_lock():
        state = store._load_locked()
        active, history, target = _rollback_target_locked(store, state, plugin_id, to)
        target_manifest = manifest_compatibility_info(
            _read_snapshot_manifest_toml(store, target),
            label=f"Retained plugin snapshot '{plugin_id}'",
        )
        current_manifest = manifest_compatibility_info(
            _read_snapshot_manifest_toml(store, active),
            label=f"Installed plugin '{plugin_id}'",
        )
        return {
            "plugin_id": plugin_id,
            "target": {
                "id": plugin_id,
                "name": target.get("name"),
                "version": target.get("version"),
                "digest": target.get("digest"),
                "marketplace": target.get("marketplace"),
                "mode": target.get("mode"),
                "contract": target_manifest["contract"],
                "requires": target_manifest["requires"],
                "scopes": target_manifest["scopes"],
                "manifest_sha256": target_manifest["manifest_sha256"],
                "manifest_toml": target_manifest["manifest_toml"],
            },
            "current": {
                "version": active.get("version"),
                "digest": active.get("digest"),
                "contract": current_manifest["contract"],
                "requires": current_manifest["requires"],
                "scopes": current_manifest["scopes"],
                "manifest_sha256": current_manifest["manifest_sha256"],
            },
            "instances": _instance_public_rows(state, plugin_id),
            "to": target.get("version") or target.get("digest"),
        }


def uninstall_plugin(store: RunnerStore, plugin_id: str) -> None:
    with store._file_lock():
        state = store._load_locked()
        bundle = state.get("plugins", {}).get(plugin_id)
        if not isinstance(bundle, dict) or not isinstance(bundle.get("active"), dict):
            raise RunnerError(f"Plugin '{plugin_id}' is not installed.")
        active = bundle["active"]
        history = [rec for rec in bundle.get("history", []) if isinstance(rec, dict)]
        users = [
            i
            for i in state.get("instances", [])
            if isinstance(i, dict) and i.get("plugin_id") == plugin_id
        ]
        if users:
            names = ", ".join(str(i.get("name") or i.get("id")) for i in users)
            raise RunnerError(
                f"Plugin '{plugin_id}' is used by instance(s): {names}. Remove those instances first."
            )
        records = [active, *history]
        # Validate all snapshot paths (including symlink guards) before saving state.
        for rec in records:
            _plugin_snapshot_path(store, rec)
        state["plugins"] = {
            pid: item
            for pid, item in state.get("plugins", {}).items()
            if pid != plugin_id
        }
        state.setdefault("pending_updates", {}).pop(plugin_id, None)
        store._save_locked(state)
        removed: set[str] = set()
        errors: list[str] = []
        for rec in records:
            rel = str(rec.get("path") or "")
            if not rel or rel in removed:
                continue
            removed.add(rel)
            try:
                _safe_remove_plugin_snapshot(store, rec)
            except (OSError, RunnerError) as exc:
                errors.append(str(exc))
        if errors:
            raise RunnerError(
                f"Plugin '{plugin_id}' was uninstalled but snapshots could not be removed: "
                + "; ".join(errors)
            )
