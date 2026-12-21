# Chavanni Runner

`chavanni-runner` is an optional local companion for running extensions in the background with a UI instead of
shell scripts. It ships from the main Chavanni repository as a separate command/process: core web and CLI
never import or spawn it, and every extension still works standalone with `chavanni/1` HTTP tokens.

## What it provides

- Loopback-only local UI at `http://127.0.0.1:4310` with token login.
- Official marketplace (`https://github.com/shantanugoel/chavanni-extensions.git`) plus custom local/Git marketplaces.
- Multiple independent extensions (runner instances) of the same plugin, each with its own URL, extension ID,
  token, scopes, settings and local secrets.
- Immutable plugin snapshots with update previews, compatibility preflight, staged Chavanni manifest/scope
  updates, retained previous snapshots/rollback, supervised service processes with crash backoff, one-shot
  tool runs and bounded redacted logs.
- Extension-owned automatic schedules (`auto_check_minutes`, default `0` off).

**Settings → Connections** remains authoritative for scopes, trust, settings, PAN limits, actions and
approvals. The runner stores only the local Chavanni URL/token, plugin-declared secret env values, snapshots
and process state.

## Start

From a Chavanni checkout:

```bash
uv sync --python 3.12
uv run chavanni-runner serve
```

The command prints an authorized URL (`http://127.0.0.1:4310/#token=...`) and the token file path
(`~/.config/chavanni-runner/api_token`). The token is in the URL fragment, never server logs or HTML. Only one
runner can use a runner home at a time.

Options: `--home <dir>` (`CHAVANNI_RUNNER_HOME`) and `--port <port>` (`CHAVANNI_RUNNER_PORT`). The server
binds loopback only; API calls require Bearer auth, loopback `Host` and same-origin `Origin` for mutations. Do
not expose it through a network proxy.

## First setup

The UI tabs are **Extensions**, **Plugins** and **Marketplaces**. An *extension* is an installed plugin connected to
Chavanni with its own ID and token; the API and CLI still call these records `instances`.

1. Start the runner and open the authorized URL. **Extensions** is the primary tab.
2. Click **Add extension** and follow the 3-step wizard:
   - **Step 1 · Choose plugin:** pick any available or installed plugin. Choosing an uninstalled official plugin
     installs its private snapshot when you click **Install & continue**. Untrusted/custom plugins show an
     in-wizard trust checkbox first. If the official marketplace is pending/error, use the inline **Refresh
     marketplace** button.
   - **Step 2 · Connect to Chavanni:** in Chavanni **Settings → Connections**, click **Add connection →
     Extension from manifest**, paste the manifest and approve scopes. In the success panel click **Copy
     runner setup** (one block with `CHAVANNI_URL`, `CHAVANNI_EXTENSION_ID` and `CHAVANNI_TOKEN`) and paste it
     into the single **Paste connection setup from Chavanni** box. The runner then shows the imported Chavanni
     URL, extension ID and token status as read-only fields (the token stays hidden and in memory); use
     **Replace connection setup** to paste a different connection. For another copy of an already-connected
     plugin, use **Add connection → Extension from manifest** or the existing type's **Add instance** under
     Extensions, then copy its runner setup.
   - **Step 3 · Configure & start:** name the extension, enter any declared secret env variables (and a working
     folder for tools), then **Create extension** / **Create & start**. Service extensions can start immediately;
     tools run on demand from their card.
3. Optional automatic checks: set `auto_check_minutes` in **Chavanni → Connections** per extension. The extension
   owns the loop; the runner only supervises the process.
4. **Plugins** manages snapshots separately: installed plugins (with **Set up extension**, **Preview update**,
   **Uninstall** and “Used by N extensions”), available plugins and counts. **Preview update** shows version,
   source/trust changes, manifest/`requires` changes, compatibility with each connected Chavanni and running
   service instances that will restart before you confirm. Updates whose Chavanni connection manifest or newly
   requested scopes are not ready are **staged** instead of activated: the card lists affected connections with
   **Copy manifest** and **Open Chavanni Connections** links, and **Check & activate** retries after you update
   the manifest or approve scopes. Compatibility-blocked updates (missing contract/feature) are rejected;
   unreachable Chavanni or old cores warn and are recorded as **compatibility unverified** rather than blocking
   rollback. **Snapshots & rollback** lists retained versions; rolling back checks compatibility and digest
   integrity, switches the local snapshot and restarts running services. **Edit** on an extension keeps the same
   connection-first ordering: URL, manifest/copy, extension ID, token status/replace, then settings.

## Service vs tool plugins

- **Service** plugins run long processes (Mail fetcher and Corporate actions use `--listen`). Unexpected exits
  restart with backoff; crash loops set `crash_loop` and tell you in logs. On explicit restart/upgrade failure
  the instance is reported failed and follows retry/crash-loop rules; check logs or stop it.
- **Tool** plugins are one-shot commands (Push CLI and converters). Set **Working folder** (absolute existing
  directory; default user home) and **Run arguments** (shell-style quoting, without a shell), then **Run
  once**. Relative file paths resolve from the working folder; absolute paths work as-is. CLI equivalent:
  `chavanni-runner instance start <id> --arg ...`, with `--workdir` on `instance add/update`.

## CLI

```bash
chavanni-runner status
chavanni-runner marketplace list
chavanni-runner marketplace add my-marketplaces https://example.com/my-marketplaces.git
chavanni-runner marketplace update my-marketplaces
chavanni-runner plugin list
chavanni-runner plugin manifest mail-fetcher
chavanni-runner plugin install mail-fetcher
chavanni-runner plugin install demo-ext --marketplace my-marketplaces --trust
chavanni-runner plugin upgrade mail-fetcher --dry-run
chavanni-runner plugin upgrade mail-fetcher
chavanni-runner plugin history mail-fetcher
chavanni-runner plugin rollback mail-fetcher
chavanni-runner plugin uninstall mail-fetcher
chavanni-runner instance add "Gmail statements" --plugin mail-fetcher \
  --url http://127.0.0.1:8765 --extension-id mail-fetcher \
  --token chv_... --env CHAVANNI_IMAP_HOST=imap.gmail.com \
  --env CHAVANNI_IMAP_USER=you@example.com --env CHAVANNI_IMAP_PASSWORD=app-password --start
chavanni-runner instance list
chavanni-runner instance logs gmail-statements
chavanni-runner instance stop gmail-statements
chavanni-runner instance remove gmail-statements
chavanni-runner plugin uninstall mail-fetcher
```

Tool instance arguments:

```bash
chavanni-runner instance start push-cli --arg statement.pdf
chavanni-runner instance add ... --plugin converters --workdir /path/to/statements
chavanni-runner instance start converters --arg groww --arg groww_stocks_pnl_report.csv
```

External/untrusted plugins require `--trust` on install/upgrade. `plugin upgrade --dry-run` prints the update
preview (including compatibility) without switching snapshots. During `plugin upgrade`, missing contracts or
required Chavanni feature tokens block activation; a mismatched connection manifest or pending new scopes prints
the connections to fix and leaves the update staged, so rerun `plugin upgrade <id>` after updating the manifest
or approving scopes in Chavanni Connections. Unreachable/old Chavanni warns and marks the activation
`compatibility unverified`. The runner keeps the active snapshot plus two previous snapshots per plugin;
successful activation prunes older ones, while a failed service restart keeps all snapshots and marks the active
snapshot failed so you can inspect logs and roll back. Rollback verifies the retained snapshot digest, refuses
tampered content, and runs the same contract/feature preflight (missing features block; unreachable warns).
A plugin's service/tool mode cannot change while extensions use it; remove them first. An update preview is bound
to the previewed digest/source, so if the marketplace changes before confirmation, review again.
`plugin install`/`upgrade`/`rollback` exits non-zero if a running service failed to restart. `plugin rollback`
defaults to the previous snapshot or accepts `--to <version|digest>`. Uninstalling removes the active and
retained snapshots. Marketplace refresh is catalogue-only; plugin code changes only on explicit
install/upgrade/rollback.

## Files, logs and security

Runner home default `~/.config/chavanni-runner` (0700 dirs, 0600 files):

- `state.json` — official/custom marketplaces, installed snapshots with retained history, instances, desired
  state and any staged plugin updates
- `api_token` — local runner API token
- `instances/<id>.env.json` — that instance's Chavanni token and declared secret env values
- `logs/<id>.log` + `.log.1` — redacted, bounded logs (512 KB rotation)
- `plugins/` — immutable installed plugin snapshots (active plus retained previous versions)
- `marketplaces/` — custom marketplace snapshots
- `official-marketplace/` — official marketplace cache (isolated from custom names)

Secrets are never returned by the API; UI secret fields start blank and edit shows whether a value is set.
Logs redact the instance token and declared secret values but can still contain plugin output—treat the runner
home as private. Core backups do not include it. Uninstalling a plugin requires removing its extensions first;
removing an extension deletes its secret file and logs.

If you used a pre-release bundled marketplace, old plugin records may invoke removed global console commands;
upgrade or reinstall those plugins explicitly to switch to snapshot-local launchers. Starting a legacy
instance with a missing command reports an actionable upgrade error.

## Docker / Compose

Chavanni's root `Dockerfile` includes `chavanni-runner`, `git`/`openssh-client` and Python deps
`httpx`/`openpyxl`. The default `docker-compose.yml` runs the runner as a separate `runner` service from
that same image, with host networking (Linux or Docker Desktop with host networking enabled) so its
loopback-only UI and Chavanni at `http://127.0.0.1:<CHAVANNI_PORT>` are reachable:

```bash
docker compose up -d --build
docker compose logs -f runner
```

Open the authorized URL printed by the runner (`http://127.0.0.1:4310/#token=...`). Remove the `runner`
service from `docker-compose.yml`, or start only `docker compose up -d web scheduler`, if you do not want
it. Run runner CLI commands with `docker compose exec runner chavanni-runner ...`.

State lives in volume `chavanni-runner-data` at `/data`. The official URL is baked in; tests/self-hosters may
set `CHAVANNI_RUNNER_OFFICIAL_MARKETPLACE_URL` and must also set
`CHAVANNI_RUNNER_TRUST_OFFICIAL_MARKETPLACE=1` to treat a non-default override as first-party trusted. Mount
tool working folders into the container and set an instance working folder or use absolute container paths.

See [Marketplaces and plugin authoring](marketplace.md) for plugin format and custom sources.
