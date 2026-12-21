# CLI & MCP

## CLI commands

Run commands from the repository with `uv run chavanni ...` (outside Docker), or inside Docker with `docker compose exec web chavanni ...` / `docker compose run --rm web chavanni ...`.

Data commands accept `--sample` to use the disposable sample data set. Without it they use your real data and print `Data source: real data (...)` at the start. Read-only `--sample pans`, `--sample secret list` and `--sample mcp` do not create sample data; if none exists they print `No sample data yet. Open the app and choose Explore with sample data first` and create nothing. `auth` and `mcp-token` always belong to the real installation and refuse `--sample`. MCP prints its data source to stderr and includes it in the server description/HTTP header.

| Command | Purpose |
| --- | --- |
| `chavanni migrate [--yes]` | Apply SQLite migrations and enable WAL mode. Existing older databases print the from/to versions and `backups/pre-migration` folder and ask for confirmation; non-interactive runs need `--yes`. Fresh empty data folders need no prompt. |
| `chavanni web [--host 127.0.0.1] [--port 8765] [--forwarded-allow-ips ...]` | Serve the SPA, `/api/*` and Streamable HTTP `/mcp`; prints the local URL. Passkeys require `localhost` or a domain name. |
| `chavanni scheduler [--poll-seconds 20]` | Run the database-backed IST scheduler for sync and backup jobs. This is the only scheduler. |
| `chavanni mcp [--sample] [--http] [--host 127.0.0.1] [--port 8766]` | Start the MCP server over stdio (default) or standalone Streamable HTTP with `--http` (plain HTTP, loopback by default). |
| `chavanni mcp-token create [--label "..."] [--expires-in-days N \| --no-expiry] [--pan-id <id> ...]` | Create an MCP Bearer token. Default expiry 90 days, range 1–3650; `--pan-id` limits it to selected PANs. |
| `chavanni mcp-token list` | List tokens (read-only; does not create or upgrade the database). |
| `chavanni mcp-token revoke <token_id>` | Revoke a token. |
| `chavanni pans` | List each PAN's label, opaque `pan_id` and masked PAN (never the full PAN). Use `pan_id` with `mcp-token create --pan-id`. Read-only. |
| `chavanni import <file> [--source ...] [--password ...] [--pan ...] [--include-conflicts] [--unmatched-depository add\|skip] [--force-reparse] [--commit]` | Preview (default) or commit a CAS PDF, Zerodha, CDSL Easi file, CSV or Chavanni CSV. `--unmatched-depository` answers all depository questions; `--force-reparse` is required to replace already imported conflict rows. `--commit` prints the committed line and runs a foreground price refresh. |
| `chavanni run <job>` | Run one job: `sync-nav`, `sync-nps-nav`, `sync-bhavcopy`, `sync-historical-nav`, `sync-historical-equity`, `sync-equity-metadata`, `sync-mf-portfolios`, `sync-benchmark`, `sync-all`, or `backup`. |
| `chavanni secret set <name>` / `chavanni secret list` | Store a secret from an interactive prompt (AES-256-GCM encrypted) or list secret names. `list` is read-only. |
| `chavanni auth bootstrap` / `chavanni auth create-session` | Issue a 15-minute single-use passkey bootstrap token or create a local full session ID. |
| `chavanni export-openapi --output <path>` | Write the FastAPI OpenAPI JSON schema without opening the database. |
| `chavanni seed-demo` | Seed a realistic two-PAN family demo portfolio into the **real** ledger unless `--sample` is passed. |
| `chavanni restore <file> [--yes]` | Replace the database with a checked backup (or decrypt an encrypted full backup, prompting for its passphrase). The current state is saved first. |
| `chavanni backup-encrypted <file> [--overwrite]` | Write one complete encrypted backup containing database, master key, config, installation id and raw statements. Alias: `backup-full`. |

`chavanni-runner` is a separate optional local command (not part of `chavanni` CLI and never started by core) for installing marketplace plugins and supervising extension instances; see [Runner](runner.md) and [Marketplaces](marketplace.md).

**Schema upgrades:** only `migrate` and the long-running services (`web`, `scheduler`, `mcp`) upgrade the schema on start. Every other command refuses an out-of-date existing database, exits non-zero, and points you to `chavanni migrate`. See [Getting Started](getting-started.md#upgrading).

`pans`, `secret list` and `mcp-token list` read only an existing current-schema database and create nothing when it is missing or older. On a writable folder they may create SQLite `-shm`/`-wal` sidecars beside a current WAL database, as any service does; on a read-only folder they fall back to immutable reads only when no sidecars exist. `restore` is the explicit recovery path for older backups.

## MCP server

Chavanni exposes 13 read tools plus 3 write tools (`submit_statement`, `propose_change`, `publish_report`). Write tools need the matching `submit:statements`, `propose:*` or `publish:reports` token scope; legacy MCP tokens are read-only.

| Tool | Returns |
| --- | --- |
| `list_pans` | Labels, masked PANs and opaque `pan_id`s visible to the token |
| `get_overview` | Net worth, invested, gains, TWR and XIRR; TWR covers the whole history up to `as_of` and reports `twr_period_start`, `twr_period_end` and `twr_period_note` |
| `get_data_health` | Feed and data quality issues |
| `get_holdings` | Current holdings with quality flags |
| `get_unmatched_sales` | Sales needing cost, date, price or earlier purchase |
| `get_lots` | Open FIFO lots with cost and purchase date quality |
| `list_events` | Ledger events in the requested scope |
| `get_reconcile_status` | Statement reconciliation comparisons |
| `get_job_status` | Recent feed/job run status (no PAN data; available to any valid token) |
| `get_realized_gains` | Realized gains for a PAN and financial year |
| `get_tax_harvesting` | Harvesting candidates and headroom |
| `get_look_through` | Look-through company exposure and coverage |
| `get_income_summary` | Dividends and interest for a PAN and financial year |

Every tool that takes a person accepts a label, full or masked PAN, or the opaque `pan_id` from `chavanni pans`. An unknown person is an error naming only the people the token may see, with label and masked PAN. Invalid financial years, dates, `instrument_id`s and overlap percentages are also errors.

### MCP over stdio vs HTTP

- **stdio (`chavanni mcp`):** runs as your user and reads the database directly. It has no token or PAN restriction and can read every PAN. Anything that can launch the command, such as your AI client, sees the whole household.
- **HTTP (`/mcp` on `chavanni web`, or `chavanni mcp --http`):** requires `Authorization: Bearer chv_...`. Tokens can expire and be limited to selected PANs; limited tokens cannot read or ask for other PANs, and their results report scope `"Selected PANs"` instead of `"Family"`. Expired and revoked tokens return `401`.
- `chavanni mcp --http` binds to `127.0.0.1` by default and speaks plain HTTP. Binding it to another address sends Bearer tokens and portfolio data unencrypted and prints a warning. Use a TLS reverse proxy in front or serve `/mcp` through `chavanni web` behind Caddy.

Token CRUD is available in **Settings → Connections** or via `chavanni mcp-token`. Extension tokens, scopes, actions and the shared Inbox → To review queue are described in [Extensions](extensions.md). Find `pan_id`s with `chavanni pans` or `list_pans`. Token labels, person labels and names are length-limited and reject invisible/control characters. Tokens are masked to `chv_***` in logs, including when sent in a query string or percent-encoded.

### MCP write tools

`submit_statement`, `propose_change` and `publish_report` mirror the REST ingest, change and show doors. They use the same scoped tokens, receipts and To review queue as any other extension, so an agent sees exactly what the owner sees. Example prompts:

- "Read this unfamiliar CSV, suggest a column mapping, and submit it as a standard statement for review."
- "Turn this one-off PDF into a standard statement JSON and submit it."
- "Explain this Reconcile mismatch as a card on that holding."
- "Read this demerger filing and propose the cost split as a corporate action."

Everything an agent submits waits in **Inbox → To review** unless the owner enabled auto-apply for clean files.
