# Getting Started

Chavanni runs on Linux. Install directly with `uv` + `pnpm`, or with Docker Compose.

## Requirements

- `git`
- Direct: [`uv`](https://docs.astral.sh/uv/) (Python 3.12) and Node.js 24+ with [`pnpm`](https://pnpm.io/installation)
- Docker: Docker Engine + Compose v2 and a TLS reverse proxy for HTTPS

No paid APIs or accounts are required.

## Option 1 — Direct install

```bash
git clone https://github.com/shantanugoel/chavanni.git
cd chavanni
uv sync --python 3.12
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build
uv run chavanni migrate
uv run chavanni auth bootstrap
CHAVANNI_COOKIE_SECURE=0 uv run chavanni web --host 127.0.0.1 --port 8765
```

Open `http://localhost:8765` (use `localhost`, not `127.0.0.1`, for passkeys). Paste the bootstrap token,
create a passkey and save the recovery key shown once.

- Local plain HTTP only: `CHAVANNI_COOKIE_SECURE=0`.
- Data defaults to `~/.local/share/chavanni`; config to `~/.config/chavanni`. Override with
  `CHAVANNI_DATA_DIR` / `CHAVANNI_CONFIG_DIR`; empty values are refused.
- To load the demo portfolio into a **real** ledger: `uv run chavanni seed-demo` (use a disposable data folder).
- `uv run chavanni auth bootstrap` creates a new 15-minute single-use token.

## Option 2 — Docker Compose

```bash
git clone https://github.com/shantanugoel/chavanni.git
cd chavanni
mkdir -p ~/.local/share/chavanni ~/.config/chavanni
cp .env.example .env
# Edit .env: CHAVANNI_HOSTNAME, CHAVANNI_RP_ID, CHAVANNI_ORIGIN
docker compose up -d --build
docker compose exec web chavanni auth bootstrap   # paste this token on the setup screen
```

With the default `.env`, open `https://chavanni.home.example.com` through Caddy. The `web`, `scheduler` and optional `runner` services share the same image and host bind mounts; `runner` uses host networking so its loopback-only UI is at `http://127.0.0.1:4310` (find its authorized URL in `docker compose logs runner`). Start only the web app with `docker compose up -d web`, omit `runner` from `docker compose up`, or remove the `runner` service from `docker-compose.yml` if you do not want it.

### Published container image

Releases publish a public multi-arch (`linux/amd64`, `linux/arm64`) image to GitHub Container Registry as `ghcr.io/shantanugoel/chavanni`, tagged with the version (`0.3.2`), major/minor (`0.3`) and `latest`. To run the published image instead of building from source:

```bash
docker pull ghcr.io/shantanugoel/chavanni:0.3.2
# In .env: CHAVANNI_IMAGE=ghcr.io/shantanugoel/chavanni:0.3.2
docker compose up -d --no-build
docker compose exec web chavanni auth bootstrap
```

With the default `.env`, open `https://chavanni.home.example.com` through Caddy. `web`, `scheduler` and
`runner` share the image and host mounts. `docker compose up -d web` starts only the web app; remove the
`runner` service or select `web scheduler` if you do not want the runner.

Published multi-arch image (`linux/amd64`, `linux/arm64`): `ghcr.io/shantanugoel/chavanni`, tagged `0.3.1`,
`0.3` and `latest`. Set `CHAVANNI_IMAGE=ghcr.io/shantanugoel/chavanni:0.3.1` and run `docker compose up -d
--no-build`.

### Local plain-HTTP Docker trial

Set in `.env` (or export before `docker compose up`):

```bash
CHAVANNI_HOSTNAME=localhost
CHAVANNI_RP_ID=localhost
CHAVANNI_ORIGIN=http://localhost:8765
CHAVANNI_COOKIE_SECURE=0
```

Then open `http://localhost:8765`. For non-1000 host users, add `CHAVANNI_UID=$(id -u)` and `CHAVANNI_GID=$(id
-g)`; rootless Docker/Podman bind mounts use `0:0`.

## First run and sample data

An empty installation offers **Import statements** (recommended: detailed CAMS/KFintech CAS with dates and
transactions) or **Explore with sample data**.

Sample data lives in `<data_dir>/sample/` with its own database, imports, backups, locks and master key. While
sample mode is active, jobs/feeds are skipped and writes stay in the sample folder. Click **Leave** or switch
data mode in the UI; leaving deletes only the sample folder. CLI/MCP use real data unless `--sample` is
passed; auth/tokens always use the real installation.

## HTTPS, hostname and passkeys

WebAuthn requires `localhost` or a DNS name; IP addresses are refused.

1. Point a stable hostname (for example `chavanni.home.example.com`) at the machine.
2. Set:
   - `CHAVANNI_HOSTNAME=chavanni.home.example.com`
   - `CHAVANNI_RP_ID=chavanni.home.example.com` (bare hostname)
   - `CHAVANNI_ORIGIN=https://chavanni.home.example.com`
   - `CHAVANNI_COOKIE_SECURE=1` (default)
3. Terminate HTTPS on 443 and proxy to `127.0.0.1:8765`. `deploy/Caddyfile` is a Cloudflare DNS-01 Caddy example.
4. Open the HTTPS URL with the bootstrap token and create your passkey.
5. After a hostname change, sign in with the recovery key under **Settings → Security & Secrets**, or run
   `chavanni auth create-session`, then register a new passkey.

Do not expose plain HTTP on a network.

## Native systemd

`deploy/systemd/chavanni-web.service` and `chavanni-scheduler.service` run `~/.local/bin/chavanni`:

```bash
mkdir -p ~/.local/bin ~/.config/systemd/user
ln -sf "$PWD/.venv/bin/chavanni" ~/.local/bin/chavanni
cp deploy/systemd/chavanni-web.service deploy/systemd/chavanni-scheduler.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now chavanni-web.service chavanni-scheduler.service
loginctl enable-linger "$USER"
```

Optional `KEY=value` settings go in `~/.config/chavanni/chavanni.env` (for example `CHAVANNI_DATA_DIR`,
`CHAVANNI_HOSTNAME`). If upgrading from old per-job timers, disable/remove
`chavanni-{sync-nav,sync-bhavcopy,sync-mf-portfolios,backup}.{service,timer}` first.

## Optional extension runner

The runner is optional and separate from the web/scheduler. It is never started by core.

```bash
uv run chavanni-runner serve
```

Open the printed authorized loopback URL (`http://127.0.0.1:4310/#token=...`). The runner registers the
official first-party marketplace (`https://github.com/shantanugoel/chavanni-extensions.git`) and fetches it in
the background; if it is **pending** or errors, use **Marketplaces → Refresh**.

1. In the runner open **Extensions → Add extension**.
2. **Step 1:** choose a plugin; the runner installs its snapshot if needed (untrusted marketplace plugins require a trust checkbox).
3. **Step 2:** open Chavanni **Settings → Connections → Add connection → Extension from manifest**, paste the displayed manifest, approve scopes, then click **Copy runner setup** in the success panel and paste the single setup block into the runner. The URL, extension ID and token then appear as read-only fields (token hidden); **Replace connection setup** lets you paste another.
4. **Step 3:** name the extension, enter any declared secret environment variables/working folder, and save/start.
5. `auto_check_minutes` defaults to `0` (off); enable per extension in Connections.

The runner is part of the regular `docker-compose.yml` and uses the same image. It runs with host
networking (Linux or Docker Desktop with host networking enabled) so the loopback-only UI and Chavanni at
`http://127.0.0.1:<CHAVANNI_PORT>` are reachable:

```bash
docker compose up -d --build
docker compose logs -f runner
```

Remove the `runner` service or start only `docker compose up -d web scheduler` if you do not want it.

See [Runner](runner.md), [Marketplaces](marketplace.md) and [Extensions](extensions.md).

## Upgrading

Only `chavanni migrate` and long-running services (`web`, `scheduler`, `mcp`) upgrade the schema. Other
commands refuse an out-of-date database with a message to run `chavanni migrate`. Migrations take a checked
`backups/pre-migration/` copy first and roll back completely on failure.

- **Direct:** stop web/scheduler, `git pull --ff-only`, `uv sync --python 3.12`, rebuild frontend (`pnpm --dir
  frontend install --frozen-lockfile && pnpm --dir frontend build`), start services again (they migrate on
  start) or run `uv run chavanni migrate`.
- **Docker:** pull new code/image, `docker compose up -d --build` (or `--no-build` with published image);
  services upgrade on start. Explicit: `docker compose run --rm web chavanni migrate --yes`.
- **systemd:** pull/rebuild as direct, then `systemctl --user restart chavanni-web chavanni-scheduler`.
- **CLI:** `uv run chavanni migrate` (non-interactive needs `--yes`).

See [Operations](operations.md#backups-and-restore) for recovery.
