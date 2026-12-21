# Architecture

Chavanni is a local-first Indian portfolio and tax workbench for a multi-PAN household. Multiple thin Python
processes share one pure-Python domain library and one SQLite database. The code prioritizes deterministic
accounting, local privacy and read-only automation.

New here? Start with [Getting started](getting-started.md). For module-level usage see [CLI &
MCP](cli-and-mcp.md), [Operations](operations.md) and [Development](development.md).

## Runtime boundaries

```mermaid
flowchart LR
  owner["Owner in browser"] -->|LAN HTTPS + passkey| caddy["Caddy (HTTPS)"]
  caddy --> web["chavanni web<br/>FastAPI + SPA + /mcp"]
  ai["MCP client"] -->|stdio or Bearer token| mcp["chavanni mcp"]
  sched["chavanni scheduler"] --> cli["chavanni.cli"]
  runner["chavanni-runner<br/>(optional, separate process)"] -->|scoped chavanni/1 HTTP| web
  runner --> plugins["Immutable plugin snapshots"]
  web & mcp & cli --> core["chavanni.core"]
  core --> db[("SQLite WAL")]
  core --> feeds["Public market feeds"]
```

| Process | Entry point | Database access | Responsibility |
| --- | --- | --- | --- |
| Web app | `chavanni web` | Read-write through `LedgerCache` | SPA, `/api/*`, Streamable HTTP `/mcp` |
| MCP server | `chavanni mcp [--http]` | Read-only (`?mode=ro`, `query_only=ON`) | Portfolio/tax tools over stdio or HTTP |
| Scheduler | `chavanni scheduler` | Read-write | Runs enabled feed/backup jobs from DB settings |
| CLI/jobs | `chavanni run`, `import`, etc. | Read-write with `flock` | One-shot jobs, imports, backups, migrations |
| Restore | `chavanni restore` | Exclusive lock | Replaces the database from a checked backup |
| Extension runner | `chavanni-runner serve` | No database access | Optional local extension supervisor/UI/API |

**Boundaries that matter:**

- `chavanni.core` owns business rules; web, MCP and CLI are adapters.
- The web server never imports or spawns `chavanni_runner`. The runner is a separate optional command/image
  that talks to core over scoped HTTP tokens.
- Extensions never write the ledger directly. They submit files, change proposals and reports through the
  extension API; owner approval happens in Chavanni.
- Sample data is an isolated data set under `<data_dir>/sample/`. Switching modes changes which folder
  services use, not the code path.

## Repository map

| Path | Contents |
| --- | --- |
| `src/chavanni/core/` | Domain: `ledger/`, `ingest/`, `feeds/`, `tax/`, `analytics/`, `db/`, `extensions/`, jobs, scheduler, config, clock |
| `src/chavanni/web/` | FastAPI app, auth/session/CSRF, API routes, static SPA hosting |
| `src/chavanni/mcp/` | Read/write MCP tools and token scoping |
| `src/chavanni/cli/` | `chavanni` CLI command dispatch |
| `src/chavanni_runner/` | Optional `chavanni-runner` CLI/UI/API, supervisor, marketplace, plugin snapshots |
| `frontend/` | React 19 + Vite SPA, Vitest tests, Playwright tests |
| `deploy/` | Caddy and systemd examples |
| `tests/` | Backend, accounting, security, API, runner and E2E suites |
| `scripts/` | `check.sh`, fixture checks, privacy scan, display helpers |

## Storage and state

- **Data directory:** `~/.local/share/chavanni` (`CHAVANNI_DATA_DIR`) contains `chavanni.db`, WAL sidecars,
  `imports/`, `backups/`, `locks/`, `sample/` and `active-mode`.
- **Config directory:** `~/.config/chavanni` (`CHAVANNI_CONFIG_DIR`) contains `config.toml`, `master.key` and
  `installation_id`.
- **Permissions:** directories are `0700` and files `0600`. Startup and writes tighten permissions only on
  files Chavanni owns.
- **SQLite:** stdlib `sqlite3` with WAL, foreign keys on and `busy_timeout`. Writes use `BEGIN IMMEDIATE`.
  Migrations are numbered SQL files; current schema version is **3** (`001_initial`, `002_extension_contract`,
  `003_extension_instances`). Only `migrate` and long-running services upgrade an existing schema.
- **Sample mode:** separate database, imports, backups, locks and master key. Feed/job writes are skipped
  while sample mode is active. Auth and tokens always use the real installation.
- **Cache:** `LedgerCache` caches parsed ledger snapshots keyed by `as_of` and table/content fingerprints.
  Operational-table writes (sessions, jobs, tokens) do not invalidate ledger reads.
- **Backups:** local daily/monthly copies use SQLite's online backup API and integrity checks. Encrypted full
  backups include the database, master key, `config.toml`, installation ID and raw statements. Restore
  validates and stages changes before replacing live files. The optional runner keeps its own home
  (`~/.config/chavanni-runner`) outside core backups.

For commands and recovery details, see [Operations](operations.md).

## Ingestion and ledger

### Ledger model

- `ledger_events` is append-only, enforced by SQLite triggers. Edits, deletions and import undos append
  `REVERSAL` rows referencing the original row.
- Monetary values are stored as exact `TEXT` and parsed as `Decimal`; rounding uses explicit paisa rules, not
  binary floats.
- Instruments and accounts are normalized around Indian identifiers (ISIN, folio, demat, PRAN). Corporate
  actions (splits, bonuses, mergers/demergers) are represented as saved actions rather than mutating history.
- Reconcile compares statement balances with the replayed ledger at statement dates. Unmatched facts stay
  visible as quality/incomplete data instead of being guessed.
- **Quality model:** one shared structure (`exact`, `estimated`, `unknown`, `incomplete`) drives UI badges,
  API/MCP fields and exports. Unavailable values are `null`/`—`, never zero.
- **Undo:** import undo replays remaining imports in a scratch database and appends only the difference to the
  live ledger, preserving manual edits and prior decisions.

### Statement pipeline

1. Upload or receive a file through the web/API/extension door. Duplicate bytes are recognized by content hash.
2. Parse in a bounded child process for PDFs/workbooks. Passwords travel over stdin, never argv/env;
   oversized/damaged files fail with a plain error.
3. Stage raw statements under `imports/` and persist a review/receipt record.
4. Build a preview: new rows, duplicates, conflicts, depository questions, account/PAN routing and warnings.
5. Owner answers required questions and commits atomically; commits store the normalized parse and decisions
   so undo/replay is deterministic.

Supported inputs include detailed CAMS/KFintech CAS, NSDL/CDSL CAS, Zerodha tradebook CSV/XLSX, CDSL
Dasi/UDiFF CSV, Chavanni CSV, column-mapped CSV/XLSX, and the versioned `chavanni-statement` JSON schema.

### Market data

Feed jobs run through the scheduler and store data dates. Sources include AMFI NAV, NSE bhavcopy/equity
metadata, NPS NAV (off by default), mfapi.in and GitHub MF portfolio/history archives, and Yahoo benchmark
fallback. Per-holding lookup toggles allow disabling requests that name individual tickers or fund codes. See
[Operations](operations.md#network-access) and [NPS](nps.md).

## Tax and analytics

- **Holdings/lots:** FIFO lots with acquisition date, cost, units, holding term and quality. Manual entries
  validate dates (IST calendar) and never allow future trade dates.
- **Corporate actions:** splits, bonuses, mergers/demergers and reinvestments adjust historical units/cost
  with auditable actions. Bonus-stripping adjustments are clearly separated from paid cost.
- **Analytics:** TWR and XIRR share one cashflow/family-gift model; look-through combines holdings with
  fund/ETF disclosures using the listed-row classification rules; fee audit estimates direct vs regular drag.
- **Tax:** realized gains and Schedule 112A use the rule table in `core/tax/rules.py`, with explicit evidence
  levels and a permanent “not tax advice” disclaimer. Tax harvesting suggestions use the same rules and
  quality model. Exports/tax pack include totals, missing items and assumptions.
- **Explainability:** figures carry rule IDs, assumptions and quality reasons. See [Tax rules](tax-rules.md)
  for the authoritative reference and [Tax examples](tax-examples.md) for worked cases.

## Interfaces

- **Web/HTTP:** FastAPI serves the built SPA and `/api/*`; auth uses WebAuthn passkeys, server-side sessions
  and CSRF/Origin checks. OpenAPI is exportable via `chavanni export-openapi` and checked against frontend
  TypeScript types.
- **MCP:** 13 read tools plus write tools (`submit_statement`, `propose_change`, `publish_report`). HTTP
  tokens are scoped (`read:*`, `submit:*`, `propose:*`, `publish:*`), optionally PAN-limited and expiring;
  stdio runs locally with full read access.
- **CLI:** `chavanni` is a thin dispatcher over core jobs/commands; `chavanni-runner` is optional and separate.
- **Extensions:** scoped tokens use `/api/ext/*`; files/changes/reports land in Inbox → To review. See
  [Extensions](extensions.md), [Runner](runner.md) and [Marketplaces](marketplace.md).

## Security model

- **Local-first:** ledger, statements and PANs stay local. Sample mode makes no network requests. See
  [Operations](operations.md#what-leaves-your-machine).
- **Authentication:** passkeys use a configured `localhost`/domain RP ID, never an IP. Recovery key login
  grants only passkey replacement; bootstrap tokens are short-lived and single-use. Sessions store only
  hashes; cookies are `__Host-` + `Secure` on HTTPS.
- **PAN privacy:** screens/API/MCP/logs mask PANs. URLs use opaque `pan_id`s; query logging and error messages
  are scrubbed. Privacy mode hides amounts with fixed-width placeholders.
- **Request/parser limits:** explicit route body caps, bounded PDF/XLSX child processes, strict upload limits
  and safe retry keys for manual writes.
- **MCP tokens:** hashed, constant-time compared, optional expiry and PAN restriction; HTTP MCP binds loopback
  by default.
- **Optional runner:** loopback-only API/UI, local token authentication, loopback Host/Origin checks, CSP
  nonce shell, 0600 secret files, allowlisted process env, `shell=False`, immutable plugin snapshots, explicit
  trust for non-official marketplaces, redacted bounded logs. Core backups do not include runner secrets.

Detailed security behavior is covered by `tests/web/test_security*.py`, `tests/extensions/test_issue204_extensions.py` and
`tests/runner/test_runner_*.py`; operational guidance is in [Operations](operations.md#security).

## Verification

`./scripts/check.sh` runs lint, privacy scan, backend tests, OpenAPI/TS drift, frontend
typecheck/tests/build/size and Playwright. See [Development](development.md) for targeted runner, extension
and container checks.
