# Operations, Backups & Security

## Data folders

| Path | Contents |
| --- | --- |
| `~/.local/share/chavanni/` (`CHAVANNI_DATA_DIR`) | `chavanni.db` + WAL sidecars, `imports/`, `backups/`, `locks/`, `sample/`, `active-mode` |
| `~/.config/chavanni/` (`CHAVANNI_CONFIG_DIR`) | `config.toml`, `master.key`, `installation_id`, optional `chavanni.env` for systemd |
| `~/.config/chavanni-runner/` (`CHAVANNI_RUNNER_HOME`) | Optional runner state: API token, marketplace/plugin snapshots, logs, per-instance secret files |

Folders are created `0700` and files `0600`. Chavanni tightens group/other bits only on paths it owns; a path
owned by another user is reported, never changed. An empty or whitespace-only
`CHAVANNI_DATA_DIR`/`CHAVANNI_CONFIG_DIR` is refused rather than silently falling back.

## Network access

The ledger, statements and PANs stay local. Chavanni downloads public data:

| Service | Used for | Reveals holdings? |
| --- | --- | --- |
| AMFI | NAV feed | No |
| NSE archives | Bhavcopy and equity metadata | No |
| Protean NPS | Bulk NPS NAV feed (off by default) | No |
| GitHub / mfapi.in | Mutual-fund portfolio and historical NAV archives | No |
| Yahoo Finance | Nifty 50 benchmark fallback | No |
| mfapi.in / Yahoo Finance history | Per-fund or per-ticker price history | **Yes**, unless per-holding lookups are off |

- Disable per-holding requests in **Settings → Sync & Backups → Per-holding price lookups**
  (`per_holding_lookups_enabled = "false"`). Bulk daily feeds still run.
- **Sample mode** makes no network requests.
- The optional runner fetches Git marketplaces and installed extensions contact their own services (for
  example IMAP); those actions are separate from core and use local secrets stored in the runner home.

### PANs in URLs and logs

URLs, filters and links identify people with opaque `pan_id`s, never raw PANs. Web and HTTP MCP reject query
strings with PAN-shaped text on any path/method (`400`, no-store). The SPA strips such parameters; logs and
errors mask PAN-shaped values and `chv_...` tokens.

## Scheduled jobs and price data

Job schedules/enablement live in **Settings → Sync & Backups** as IST cron expressions. `chavanni scheduler`
is the only scheduler (Compose `scheduler` service or `chavanni-scheduler.service`).

- Impossible schedules (no run within 8 years) are refused; `29 February` is accepted.
- Missed runs are caught up once; a queued/running job is not started twice.
- Bhavcopy sync fills missing weekdays in the last 14 days (not before first trade) and records market
  holidays as no-data.
- Each feed run stores a data date; freshness uses that date, not run time.
- Daily prices are kept for held/sold holdings, benchmarks and instruments needed by calculations. After an
  import/edit leaves a holding unpriced, one background refresh fills its current price and history.
- NPS bulk NAV download is opt-in. See [NPS](nps.md).

## Backups and restore

Backups live under `<data_dir>/backups/`:

| Folder | Written by | Retention |
| --- | --- | --- |
| `daily/`, `monthly/` | `chavanni run backup` / scheduler | 14 daily, 12 monthly |
| Optional second folder | Same job, after local copy succeeds | Same retention; only files this installation wrote are pruned |
| `pre-migration/` | `chavanni migrate` or service upgrade | All |
| `pre-restore/` | `chavanni restore` | Current state before replacement |

Daily/monthly/second-folder copies are **database copies only**: no master key, `config.toml` or raw
statements. They pass `PRAGMA integrity_check` before being kept. Encrypted full backups include the database,
master key, config, installation ID and raw statements.

Core backups and restores do **not** include `~/.config/chavanni-runner/`. Back up runner secrets separately
or recreate runner instances from Chavanni Connections.

### Restore a local backup

Stop Chavanni services/processes using the database, then:

```bash
uv run chavanni restore ~/.local/share/chavanni/backups/daily/chavanni-YYYY-MM-DD.db
```

Docker Compose:

```bash
docker compose stop web scheduler runner
docker compose run --rm web chavanni restore /data/backups/daily/chavanni-YYYY-MM-DD.db
docker compose up -d
```

Restore takes an exclusive database lock, validates/stages the backup, saves the current state under
`pre-restore/` and replaces the database atomically. A failing migration or restore rolls back; the error
names the backup and schema version. Pass `--yes` when replacing existing data non-interactively.

### Second backup folder

Configure **Settings → Sync & Backups → Second backup folder**. A `.chavanni-backup-folder` marker is written
once when you confirm the folder; a missing marker is always treated as failure (for example an unmounted
drive). Another installation's marker is refused unless you explicitly use it. A failed second copy is
reported in Settings/Data Health while the local backup still succeeds.

### Raw statements

Raw files stay unencrypted (`0600`) under `<data_dir>/imports/`, named by SHA-256. They are included in
encrypted full backups but not in the plain ledger CSV export.

### Encrypted full backup / new machine

```bash
uv run chavanni backup-encrypted ~/chavanni-full-YYYY-MM-DD.chavanni-backup
uv run chavanni restore ~/chavanni-full-YYYY-MM-DD.chavanni-backup
```

The file is authenticated AES-GCM with a scrypt-derived key. The passphrase is prompted (or read from stdin),
never an argument, minimum 12 characters. Existing destinations require `--overwrite`; existing data on
restore requires `--yes`. Contents are staged/validated before touching live files.

Passkeys depend on the WebAuthn RP ID (`localhost` or configured hostname). At the same address they keep
working; after changing hostname, use the recovery key or `chavanni auth create-session` to register a new
passkey.

## Security and access

- **Passkeys:** WebAuthn with one-time 128-bit recovery key. Recovery login can only register a replacement
  passkey. First registration needs a bootstrap token or a full session from `chavanni auth create-session`.
- **Sessions:** only SHA-256 hashes are stored. Settings lists active sessions and can sign out others. Cookie
  is `__Host-chavanni_session` (`Secure; HttpOnly; SameSite=Strict`) on HTTPS.
- **Brute-force limits:** wrong recovery/bootstrap secrets are rate-limited per address and globally with
  exponential waits. Failed-attempt counters are in one process; a second web server on the same data folder
  refuses to start.
- **Proxy trust:** `CHAVANNI_FORWARDED_ALLOW_IPS` controls trusted proxy headers. Use a proxy that overwrites
  `X-Forwarded-For` (Caddy does) or narrow the allowed proxy IPs. Docker Compose defaults to `*` inside the
  container bridge.
- **Browser headers:** CSP, nosniff, frame deny, referrer policy and cross-origin isolation; API/MCP
  `no-store`; hashed assets immutable. `/docs`, `/redoc`, `/openapi.json` are disabled.
- **Request limits:** sign-in 16 KB, JSON/MCP 4 MB, imports 54 MB, GET/HEAD/DELETE/OPTIONS bodies 16 KB.
  Over-limit returns `413`; unauthenticated requests get `401` before reading the body.
- **Parsing limits:** PDF/XLSX parsing runs in bounded child processes (memory/time limits, row/column caps);
  passwords over stdin; one reader at a time.
- **MCP tokens:** hashed, constant-time comparison, optional expiry (default 90 days) and PAN restriction.
  Stdio MCP runs as the local user with full access; HTTP MCP requires Bearer tokens and binds loopback by
  default.
- **Runner:** loopback-only and local-token authenticated; no database access; separate secrets and logs. See
  [Runner](runner.md).
