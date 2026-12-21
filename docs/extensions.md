# Extensions

Extensions run outside Chavanni and use scoped HTTP tokens. Core stays small: extensions read allowed data and
submit files, change proposals or reports; **Inbox → To review** is the write path into the ledger.

First-party plugins and the author SDK live in
[chavanni-extensions](https://github.com/shantanugoel/chavanni-extensions). They add push CLI/folder watcher,
IMAP mail fetcher, Zerodha/Groww converters and a rule-based corporate-action proposer. Chavanni core never
imports or spawns them.

## Connections and instances

**Settings → Connections** is grouped into **Extensions** (manifests and scripts, with instances grouped by type), **AI assistants (MCP)** (assistant tokens, network MCP toggle and client setup), and revoked history. **Add connection** opens a side panel: choose **Extension from manifest**, **AI assistant (MCP)** or **Script token**. After creating, the panel shows the token once with **Copy token** / **Copy runner setup** and warns if you close without copying it. Per connection choose scopes, trust, PAN limit, expiry, settings and actions; revoke a connection or token any time. Restoring a backup pauses tokens until resumed.

Extension requests send:

```http
Authorization: Bearer chv_...
Chavanni-Contract: chavanni/1
Chavanni-Extension: <instance-id>/<version>
```

A manifest `id` is the extension **type**. Each connection instance gets its own server-allocated id (first
`<type>`, then `<type>-2`, …), token, scopes, PAN limits, settings, receipts and history. Use **Add instance**
on a connection (or its type header when multiple exist) to create another independent instance; its success
panel shows the one-time token and **Copy runner setup** (`CHAVANNI_URL`, `CHAVANNI_EXTENSION_ID`,
`CHAVANNI_TOKEN`). Updating a manifest applies to all instances of the type; new scopes need approval per
instance.

**Scopes:** `read:holdings`, `read:instruments.held`, `read:prices`, `read:events`, `read:tax`,
`read:reconcile`, `read:jobs`, `submit:files`, `submit:statements`, `propose:corporate_action`,
`propose:account_link`, `propose:isin_map`, `publish:reports` (`read:*` covers all read scopes).

**Trust levels:**

- **Review everything** (default) — files wait in To review; change sets always require review.
- **Auto-apply clean files** — known parser, identified account, no conflicts/duplicates/passwords; change
  sets still require review.
- **Never auto-apply**.

## Extension API

| Door | Endpoints | Behavior |
| --- | --- | --- |
| Read | `GET/POST /api/ext/read/{tool}`, `GET /api/ext/read/instruments.held`, `GET /api/ext/read/prices` | Same data as MCP read tools, PAN-scoped |
| Ingest | `POST /api/ext/files`, `POST /api/ext/statements` | Durable staging, retry key + content-hash dedup, background parse, receipts |
| Change | `POST /api/ext/changes` | Typed `corporate_action`, `account_link`, `isin_map`; scratch simulation, verbatim evidence checks, optional owner choice, stale-preview rejection, atomic apply/undo |
| Show | `POST /api/ext/reports`, `GET /api/extension-cards`, `POST /api/extension-cards/{id}/dismiss` | Declarative cards/tables/notes; no extension JS/HTML |
| Receipts | `GET/DELETE /api/ext/receipts/{id}` | States: `received`, `staged`, `needs_review`, `applied`, `rejected`, `failed`, `expired`, `withdrawn`, `undone`; optional `expires_at`, `supersedes` |
| Events | `GET /api/ext/events?after=<cursor>` | `file.*`, `import.*`, `change.*`, `settings.changed`, `reconcile.mismatch`, `action.*`, scope-filtered |
| Settings | `GET /api/ext/settings` | Non-secret values only, schema from manifest |
| Actions | `GET /api/ext/actions/next?wait=30`, `POST /api/ext/actions/{id}/progress`, `/result` | Pull-based long poll with task token; offline behavior `disable` or `queue`; lost claims fail visibly, never rerun |
| Schema | `GET /api/ext/schema/statement` | Standard statement JSON Schema v1; also [schemas/statement-v1.json](schemas/statement-v1.json) |

OpenAPI: `chavanni export-openapi --output openapi.json`.

## Standard statement JSON

External converters produce `format: "chavanni-statement"`, `version: 1` with `accounts`, `instruments`,
`events`, `snapshots`, optional `producer`/`source_kind`. Decimals are strings, dates `YYYY-MM-DD`. Schema:
[statement-v1.json](schemas/statement-v1.json). It uses the same validation, matching, duplicate, conflict and
review flow as built-in statements.

## Manifest

`chavanni-extension.toml` fields: `id`, `version`, `contract = "chavanni/1"`, `[scopes]`, optional flat
`[settings]` schema (non-secret), `[limits]` and `[[actions]]` (`id`, `label`, `when_offline = "disable" |
"queue"`). Schema: [extension-manifest.schema.json](schemas/extension-manifest.schema.json). Secrets belong in
the extension's environment, never in settings.

## Runner and marketplaces

The optional [runner](runner.md) provides a loopback UI/API, supervised extension processes and plugin
installation from the official [marketplace](marketplace.md) (`chavanni-extensions`) or custom sources.
Automatic checks remain extension-owned and off by default (`auto_check_minutes = 0`). Instances can also run
standalone with environment variables; core never starts them.

## Inbox → To review

Imports and extension changes share one queue. Statements use the preview; change sets show per-account before
→ after, evidence quote verification and owner-choice prompts. Clean items can be bulk approved;
rejected/expired/undone outcomes stay in history; applied changes undo as one unit.

## MCP write tools

The same doors are available as MCP tools: 13 read tools plus `submit_statement`, `propose_change`,
`publish_report`. Give the token the matching scopes; submissions wait in To review unless clean auto-apply is
enabled. Example prompts:

- “Read this unfamiliar CSV, suggest columns, and submit it as a statement for review.”
- “Explain this Reconcile mismatch as a card on that holding.”
- “Turn this one-off PDF into statement JSON and submit it.”
- “Read this demerger filing and propose the cost split.”
