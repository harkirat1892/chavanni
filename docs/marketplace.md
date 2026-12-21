# Marketplaces and Plugins

The runner ships with an official first-party marketplace baked into config:

```text
https://github.com/shantanugoel/chavanni-extensions.git
```

On first start it is registered locally (no network during startup) and fetched in the background. The UI/API
show `pending`, `ready`, or a sanitized `error`; **Marketplaces → Refresh** retries. A failed refresh keeps
the last valid cache and existing plugin snapshots/instances keep working. Changing the official URL never
reuses cached content from the previous source.

For tests/self-hosting, override with `CHAVANNI_RUNNER_OFFICIAL_MARKETPLACE_URL`. A non-default override is
untrusted unless `CHAVANNI_RUNNER_TRUST_OFFICIAL_MARKETPLACE=1` is also set.

## Catalogue file

A marketplace is a directory containing `chavanni-marketplace.json`:

```json
{
  "schema": "chavanni-marketplace/1",
  "id": "my-marketplace",
  "name": "My marketplace",
  "description": "Internal extensions",
  "plugins": [
    {
      "id": "demo-ext",
      "name": "Demo extension",
      "version": "0.1.0",
      "description": "What it does",
      "path": "extensions/demo"
    }
  ]
}
```

- `path` is relative to the marketplace root and must stay inside it.
- Plugin `id` values are unique across all configured marketplaces and installed plugins.
- Only regular files/directories are copied. Symlinks, special files and path traversal are rejected. `.git`,
  `.venv`/cache/build dirs and `.pyc`/`.egg-info` files are skipped.

## Plugin folder

```text
extensions/demo/
  chavanni-extension.toml   # chavanni/1 manifest
  runner.json               # chavanni-runner-plugin/1 launcher metadata
  run.py                    # snapshot-local launcher (recommended)
  src/...                   # plugin code
  vendor/...                # optional vendored SDK/dependencies
  tests/...
  README.md
```

Example `runner.json`:

```json
{
  "schema": "chavanni-runner-plugin/1",
  "mode": "service",
  "command": ["python3", "run.py", "--listen"],
  "env": ["CHAVANNI_IMAP_HOST", "CHAVANNI_IMAP_USER", "CHAVANNI_IMAP_PASSWORD"],
  "usage": "chavanni-mail --listen"
}
```

- `mode`: `service` (long-running, supervised/restarted with backoff) or `tool` (one-shot; requires `usage`).
- `command`: non-empty string list, executed with `shell=False` (never a shell).
  - **Service:** cwd is the plugin snapshot.
  - **Tool:** cwd is the instance working folder (default home); `run.py`/script arguments are resolved inside
    the snapshot.
  - **Python:** runs with the runner's interpreter (`sys.executable`) and environment dependencies (`httpx`,
    `openpyxl`). Prefer a snapshot-local `run.py`/relative executable; plugin install never runs pip.
  - Interpreter commands must run a snapshot script. Inline/module forms (`-c`, `-m`, `-e`, `--eval`),
    code/config-loading flags (`--require`, `-r`, `-I`), and unsupported flags are rejected.
- `env`: declared local secret env names. Values stay in the runner's private instance file.
  Runtime/linker/core names (`LD_*`, `DYLD_*`, `PYTHON*`, `PATH`, `HOME`, `CHAVANNI_*`, etc.) are rejected.
- `usage`: required for tool plugins; shown in UI and `plugin list`.
- Manifest ID/version/contract must match the marketplace entry; contract is `chavanni/1`. Optional
  `requires` feature tokens declare behavior the extension needs; additive changes don’t require bumping
  `contract` or republishing an unchanged extension.

Plugins still need a connection in Chavanni **Settings → Connections** for a token/scopes. The runner never
asks Chavanni to approve or write anything on its own.

## Adding marketplaces

From **Marketplaces** or CLI:

- **Local folder:** directory containing `chavanni-marketplace.json`; absolute path is stored. Refresh after edits.
- **Git URL:** `https://`, `ssh://` or `git@` URL cloned with batch mode/no prompts, `.git` stripped, tree
  validated, then privately copied. Do not put credentials in the URL.

`git` must be on `PATH`. A failed clone/validation leaves the previous marketplace unchanged. Updating a
marketplace refreshes its catalogue only; installed plugin snapshots change only on explicit
**Install**/**Upgrade**/**Rollback**. Before an upgrade the runner previews runtime metadata changes, source or
trust changes, and affected running services. External/untrusted marketplaces require explicit trust
confirmation; official plugins require only explicit install/upgrade. The runner retains the active snapshot
plus two previous snapshots per plugin for rollback (successful activations prune older ones; uninstall
removes them all). Retained snapshots are digest-verified before rollback. A plugin's service/tool mode cannot
change while extensions use it. A version-only manifest bump does not require a Chavanni connection manifest
update. The runner preflights each connected Chavanni for required feature tokens; a connection manifest update
or new scope approval is staged in Plugins until the owner updates Connections, while unreachable/old Chavanni
is warned as unverified.
Removing a marketplace refuses while an installed plugin belongs to it. Uninstall those plugins first;
retained snapshots stay usable for rollback even if their source marketplace is later removed, and are
immutable until upgraded/rolled back/uninstalled.

## Authoring checklist

1. One plugin per folder with `chavanni-extension.toml`, `runner.json`, snapshot-local launcher and tests.
2. Declare every secret env name in `runner.json`; never put secrets in settings/manifest.
3. Vendor/provision dependencies so the snapshot runs in a clean runner environment; do not rely on globally
   installed extension packages.
4. `chavanni-extensions validate` checks the catalogue, manifests and runner metadata.
5. `chavanni-extensions manifest <id>` prints a Connections manifest.
6. Follow `chavanni/1` scopes/review rules: files and proposed changes land in Inbox → To review; automatic
   checks default to `0` (off).
