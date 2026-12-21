# CLI & MCP

## CLI

Run from a checkout with `uv run chavanni ...`; inside Docker use `docker compose exec web chavanni ...` or
`docker compose run --rm web chavanni ...`.

Data commands accept `--sample`; otherwise they use real data and print `Data source: real data (...)`.
`--sample` read-only commands do not create sample data. `auth` and `mcp-token` always use real data and
refuse `--sample`.

| Command | Purpose |
| --- | --- |
| `chavanni migrate [--yes]` | Apply SQL migrations and enable WAL; existing DBs print versions/backup path and prompt unless `--yes` |
| `chavanni web [--host 127.0.0.1] [--port 8765]` | Serve SPA, API and `/mcp` |
| `chavanni scheduler [--poll-seconds 20]` | Run the DB-backed IST scheduler |
| `chavanni mcp [--sample] [--http] [--host 127.0.0.1] [--port 8766]` | MCP over stdio or standalone HTTP |
| `chavanni mcp-token create [--label ...] [--expires-in-days N \| --no-expiry] [--pan-id id ...]` | Create MCP token (default 90 days, max 3650) |
| `chavanni mcp-token list` / `revoke <id>` | List (read-only) or revoke tokens |
| `chavanni pans` | List labels, masked PANs and opaque `pan_id`s |
| `chavanni import <file> ...` | Preview or `--commit` statements; options for password, PAN, conflicts, depository answers, reparsing |
| `chavanni run <job>` | Run one job: `sync-*`, `sync-all`, `backup` |
| `chavanni secret set <name>` / `secret list` | Store encrypted secret or list names |
| `chavanni auth bootstrap` / `auth create-session` | One-time registration token or local full session |
| `chavanni backup-encrypted <file> [--overwrite]` | Write complete encrypted backup (`backup-full` alias) |
| `chavanni restore <file> [--yes]` | Restore DB/backup; saves current state first |
| `chavanni export-openapi --output <file>` | Export OpenAPI JSON |
| `chavanni seed-demo` | Seed demo portfolio (real data unless `--sample`) |

`chavanni-runner` is a separate optional command (UI/API, instances, plugin installs); see [Runner](runner.md).

**Schema upgrades:** only `migrate` and long-running services (`web`, `scheduler`, `mcp`) upgrade the schema
on start. Other commands refuse an out-of-date database and point to `chavanni migrate`.

`pans`, `secret list`, `mcp-token list` are read-only and create nothing when the DB is missing/older.
`restore` is the recovery path for older backups.

## MCP server

13 read tools plus 3 write tools (`submit_statement`, `propose_change`, `publish_report`). Write tools require
matching `submit:statements`, `propose:*` or `publish:reports` scopes; legacy MCP tokens are read-only.

| Tool | Returns |
| --- | --- |
| `list_pans` | Labels, masked PANs, opaque `pan_id`s visible to token |
| `get_overview` | Net worth, invested, gains, TWR/XIRR, TWR period note |
| `get_data_health` | Feed/data quality issues |
| `get_holdings` | Current holdings with quality |
| `get_unmatched_sales` | Sales needing cost/date/price/earlier purchase |
| `get_lots` | Open FIFO lots |
| `list_events` | Ledger events in scope |
| `get_reconcile_status` | Statement comparisons |
| `get_job_status` | Job status (no PAN data) |
| `get_realized_gains` | Gains for PAN and FY |
| `get_tax_harvesting` | Harvesting options/headroom |
| `get_look_through` | Company exposure and coverage |
| `get_income_summary` | Dividends and interest |

Person arguments accept label, full/masked PAN or opaque `pan_id`; unknown persons return errors listing only
visible people.

### Stdio vs HTTP

- **Stdio** (`chavanni mcp`): local user, direct DB, no token/PAN limit.
- **HTTP** (`/mcp` on `chavanni web`, or `chavanni mcp --http`): Bearer token required, optional expiry and
  PAN restriction; limited tokens cannot read/request other PANs and report scope `"Selected PANs"`. `mcp
  --http` defaults to `127.0.0.1`; put a TLS proxy in front if exposing it.

Create/list tokens in **Settings → Connections → AI assistants (MCP) → Create assistant token** (or
`chavanni mcp-token`). Tokens work on `/mcp` with `Authorization: Bearer ...`; client snippets are under
**Show MCP client setup**. Extension tokens use the same Connections UI; see [Extensions](extensions.md). Logs
mask tokens to `chv_***`.

### Write tools

`submit_statement`, `propose_change`, `publish_report` use the same staged/review flow as extensions. Examples:

- “Read this unfamiliar CSV, suggest a column mapping, and submit it as a standard statement for review.”
- “Turn this one-off PDF into standard statement JSON and submit it.”
- “Explain this Reconcile mismatch as a card on that holding.”
- “Read this demerger filing and propose the cost split as a corporate action.”

Submissions wait in **Inbox → To review** unless clean-file auto-apply is enabled.
