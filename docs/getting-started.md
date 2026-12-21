# Getting Started

Chavanni runs on Linux. Use either a direct install with `uv` and `pnpm`, or Docker Compose with a `web` container and a `scheduler` container.

## Requirements

- `git`
- Direct install: [`uv`](https://docs.astral.sh/uv/) (downloads Python 3.12 if needed), Node.js 24 or newer, and [`pnpm`](https://pnpm.io/installation)
- Docker install: Docker Engine with Compose v2 (plus Caddy or another TLS reverse proxy for HTTPS)

No paid APIs or accounts are required.

## Option 1: Direct install (`uv` + `pnpm`)

```bash
git clone https://github.com/shantanugoel/chavanni.git
cd chavanni
uv sync --python 3.12
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build
uv run chavanni migrate
uv run chavanni auth bootstrap   # prints a 15-minute, single-use passkey registration token
CHAVANNI_COOKIE_SECURE=0 uv run chavanni web --host 127.0.0.1 --port 8765
```

Open `http://localhost:8765` — use `localhost`, not `127.0.0.1` or another IP address, because WebAuthn only works with `localhost` or a domain name. Paste the bootstrap token on the setup screen, create your first passkey, and save the recovery key shown once.

Press Ctrl+C to stop the server. Start it again later with:

```bash
CHAVANNI_COOKIE_SECURE=0 uv run chavanni web --host 127.0.0.1 --port 8765
```

You do not need a new bootstrap token unless the previous one expired, in which case run `uv run chavanni auth bootstrap` again. If port 8765 is busy, pass another number to `--port` and open that one.

`CHAVANNI_COOKIE_SECURE=0` is only for local plain HTTP. Leave the default `Secure` cookie setting for HTTPS deployments.

Data defaults to `~/.local/share/chavanni` and settings to `~/.config/chavanni`. Set `CHAVANNI_DATA_DIR` and `CHAVANNI_CONFIG_DIR` before every `chavanni` command and before starting the server to use other folders. A variable set to an empty or whitespace-only value is refused with a clear error rather than silently falling back to the default.

For a command-line demo portfolio instead of the first-screen sample mode:

```bash
uv run chavanni seed-demo
```

This writes the made-up portfolio into your **real** ledger (it prints `Data source: real data`). Use it only in a data folder you do not plan to keep; otherwise choose **Explore with sample data** on the first screen.

## Option 2: Docker Compose (web + scheduler)

```bash
git clone https://github.com/shantanugoel/chavanni.git
cd chavanni
mkdir -p ~/.local/share/chavanni ~/.config/chavanni
cp .env.example .env
# Edit .env with your HTTPS hostname settings:
# CHAVANNI_HOSTNAME, CHAVANNI_RP_ID, CHAVANNI_ORIGIN
docker compose up -d --build
docker compose exec web chavanni auth bootstrap   # paste this token on the setup screen
```

With the default `.env`, open `https://chavanni.home.example.com` through Caddy. The `web` and `scheduler` services share the same image and host bind mounts. The scheduler starts with `docker compose up`; start only the web app with `docker compose up -d web`.

### Published container image

Releases publish a public multi-arch (`linux/amd64`, `linux/arm64`) image to GitHub Container Registry as `ghcr.io/shantanugoel/chavanni`, tagged with the version (`0.3.2`), major/minor (`0.3`) and `latest`. To run the published image instead of building from source:

```bash
docker pull ghcr.io/shantanugoel/chavanni:0.3.2
# In .env: CHAVANNI_IMAGE=ghcr.io/shantanugoel/chavanni:0.3.2
docker compose up -d --no-build
docker compose exec web chavanni auth bootstrap
```

On first install, `docker compose up -d` also creates the host data and config folders if they do not exist; set `CHAVANNI_UID` and `CHAVANNI_GID` in `.env` for non-1000 host users as described below.

The optional demo seed inside Docker also writes your **real** ledger and should only be used in a disposable data folder:

```bash
docker compose exec web chavanni seed-demo
```

### Local plain-HTTP trial without Caddy

Set these four values in `.env` (or export them before `docker compose up`):

```bash
CHAVANNI_HOSTNAME=localhost
CHAVANNI_RP_ID=localhost
CHAVANNI_ORIGIN=http://localhost:8765
CHAVANNI_COOKIE_SECURE=0
```

Then run `docker compose up -d --build`, open `http://localhost:8765`, and paste the bootstrap token there. Passkeys work on `localhost`; these are the address values the server expects for that trial.

### Host UID/GID on Linux bind mounts

If your host user is not UID 1000, write the numbers for your user into `.env` so the containers can write the bind mounts. Compose reads plain values and does not run commands in `.env`:

```bash
echo "CHAVANNI_UID=$(id -u)" >> .env
echo "CHAVANNI_GID=$(id -g)" >> .env
```

For rootless Docker or Podman bind mounts, set `CHAVANNI_UID=0` and `CHAVANNI_GID=0` instead, because container UID 0 maps directly to your host user.

## First run and sample data

After signing in, an empty installation opens with two choices:

- **Import statements** — recommended when you are ready to load your own portfolio. Use a detailed CAMS/KFintech CAS with folio dates and transactions; a summary CAS lacks dates and prices.
- **Explore with sample data** — opens a made-up family portfolio with a permanent **Sample data** banner and a one-click **Leave** button.

Sample data lives under `<data_dir>/sample/` with its own database, imports, backups, locks and master key. It never changes your real ledger; leaving deletes only the sample folder. While sample data is shown, imports, edits, jobs, backups, restore, secrets and exports stay inside the sample folder, and scheduled jobs and network feeds do not run.

CLI commands and MCP use real data unless `--sample` is passed, and print which data set they are using. Read-only `--sample` commands do not create sample data. Sign-in and MCP tokens always belong to the real installation, so `--sample` is refused for them.

## HTTPS, hostname and passkeys

Passkeys are tied to the site address and WebAuthn never allows an IP address as the relying party. For network access:

1. Give the machine a permanent DNS name, for example `chavanni.home.example.com`, that resolves from your browser (local DNS or `/etc/hosts`).
2. Set the address environment variables (direct/systemd) or `.env` values (Docker):
   - `CHAVANNI_HOSTNAME` — the hostname, for example `chavanni.home.example.com`
   - `CHAVANNI_RP_ID` — the same bare hostname, with no scheme or port
   - `CHAVANNI_ORIGIN` — `https://` plus the hostname
   - `CHAVANNI_COOKIE_SECURE=1` — the default `Secure`, `__Host-` session cookie
3. Terminate HTTPS on port 443 in a reverse proxy and forward to `127.0.0.1:8765`. `deploy/Caddyfile` is a Caddy example using Cloudflare DNS-01 to issue a certificate for a private hostname without proxying traffic through the cloud. It needs a Caddy build with the Cloudflare DNS module and a `CLOUDFLARE_API_TOKEN` with DNS edit rights:

   ```bash
   export CLOUDFLARE_API_TOKEN=...
   caddy run --config deploy/Caddyfile
   ```

4. Open `https://chavanni.home.example.com`, register a passkey with the bootstrap token, and store the recovery key shown once.
5. If you later move to a different hostname, sign in with the recovery key under Settings → Security & Secrets, or run `uv run chavanni auth create-session` (inside Docker: `docker compose exec web chavanni auth create-session`) and register a new passkey. The same applies after restoring a backup at a different address.

Never expose plain HTTP on a network without a TLS proxy. For a local trial, `CHAVANNI_COOKIE_SECURE=0` over `http://localhost:8765` is sufficient.

## Native systemd and internal HTTPS

For bare-metal Linux hosts instead of Docker, `deploy/` provides:

- `deploy/Caddyfile` — LAN HTTPS with Cloudflare DNS-01 and no cloud proxying
- `deploy/systemd/chavanni-web.service`
- `deploy/systemd/chavanni-scheduler.service`

The units run `~/.local/bin/chavanni`, so they work wherever you cloned the repository. After `uv sync` and `pnpm --dir frontend build`, point that path at your clone's virtual environment once:

```bash
mkdir -p ~/.local/bin ~/.config/systemd/user
ln -sf "$PWD/.venv/bin/chavanni" ~/.local/bin/chavanni
cp deploy/systemd/chavanni-web.service deploy/systemd/chavanni-scheduler.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now chavanni-web.service chavanni-scheduler.service
loginctl enable-linger "$USER"   # keep services running while logged out
```

Both units read optional `KEY=value` lines from `~/.config/chavanni/chavanni.env` (for example `CHAVANNI_DATA_DIR=...` or `CHAVANNI_HOSTNAME=...`). To use a `chavanni` installed elsewhere, override `ExecStart` with `systemctl --user edit <unit>`.

The scheduler is the same `chavanni scheduler` used by Docker Compose. Job times come from **Settings → Sync & Backups** and take effect without a restart.

### Switching from old systemd timers

Earlier versions shipped `chavanni-{sync-nav,sync-bhavcopy,sync-mf-portfolios,backup}.{service,timer}` with a built-in clone path. They ignored job times in Settings and would run jobs twice alongside the scheduler. Remove them before installing the units:

```bash
systemctl --user disable --now chavanni-sync-nav.timer chavanni-sync-bhavcopy.timer \
  chavanni-sync-mf-portfolios.timer chavanni-backup.timer
rm -f ~/.config/systemd/user/chavanni-{sync-nav,sync-bhavcopy,sync-mf-portfolios,backup}.{service,timer}
systemctl --user daemon-reload
```

If you changed a timer's `OnCalendar`, set the same time in Settings. Docker images no longer include `supercronic` or `deploy/crontab`.

## Optional extension runner

Extensions and marketplaces are optional. The runner is a separate local process shipped in this repository; the normal Chavanni web/scheduler does not start it.

```bash
uv run chavanni-runner serve
```

Open the authorized loopback URL it prints (`http://127.0.0.1:4310/#token=...`). It fetches its built-in first-party marketplace (`https://github.com/shantanugoel/chavanni-extensions.git`) in the background; if it shows **pending** or an error, click **Refresh** under **Marketplaces**. Install a plugin, add its manifest/connection in Chavanni **Settings → Connections** (use **Copy manifest** in the runner's Add instance wizard, or `chavanni-runner plugin manifest <id>` from the CLI), then create and start an instance with that extension ID, token and any declared secret environment variables. Automatic checks are off by default (`auto_check_minutes = 0`). See [Runner](runner.md), [Marketplaces](marketplace.md) and [Extensions](extensions.md).

With Docker, the runner has its own optional Compose file and host-networked image; the normal `docker compose up` web/scheduler stack is unchanged:

```bash
docker compose -f docker-compose.runner.yml up -d --build
docker compose -f docker-compose.runner.yml logs -f runner
```

## Upgrading

Only `chavanni migrate` and the long-running services (`web`, `scheduler`, `mcp`, including `mcp --http`) may upgrade the schema. Other commands refuse an out-of-date existing database, tell you to run `chavanni migrate`, and leave the database folder untouched.

- **Direct clone:** stop the web server and scheduler, then run `git pull --ff-only`, `uv sync --python 3.12`, `pnpm --dir frontend install --frozen-lockfile`, and `pnpm --dir frontend build`. Start the services again; they back up and upgrade on start. To migrate explicitly first, run `uv run chavanni migrate`.
- **Docker Compose:** run `git pull --ff-only` (or pull the new image), then `docker compose up -d --build` (or `docker compose up -d` with a published image). The services upgrade on start, backing up first. Explicit upgrade: `docker compose run --rm web chavanni migrate --yes`.
- **systemd:** pull the new code and rebuild the frontend as for the direct clone, then `systemctl --user restart chavanni-web chavanni-scheduler`. Each service upgrades on start.
- **CLI/scripts:** `uv run chavanni migrate` asks for confirmation on an existing older database and prints the schema versions and `backups/pre-migration` folder. Non-interactive runs refuse unless you pass `--yes`, for example `uv run chavanni migrate --yes`.

Migration writes a checked pre-migration backup under `backups/pre-migration/`. A failed migration rolls back completely. Your data, saved statements, settings and passkeys remain across upgrades. See [Backups & restore](operations.md#backups-and-restore) for recovery.
