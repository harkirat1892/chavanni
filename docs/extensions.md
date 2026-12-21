# Extensions

Extensions run outside Chavanni and talk to it with a scoped token. **Core stays small:** a token only reads through scopes, and every file or change lands in **Inbox → To review** before it touches the ledger. Nothing runs inside Chavanni.

First-party extensions and the small Python SDK live in [chavanni-extensions](https://github.com/shantanugoel/chavanni-extensions): push CLI/folder watcher, IMAP mail fetcher, Zerodha and Groww converters, and the rule-based corporate-action proposer. They use the existing UI instead of separate extension screens: Connections renders each manifest's settings and action buttons (mail fetcher, corporate-action Check now), while deliveries and proposals appear in Inbox → To review, History and holding/page cards. Push and converters are CLI tools; no extra UI is needed.

## Optional runner

For a guided setup without hand-managing shell processes, [chavanni-runner](runner.md) is an optional local companion shipped in this repository. It provides a loopback-only local UI/API, plugin and marketplace installs ([Marketplaces](marketplace.md); default official marketplace is this project's `chavanni-extensions` repository), supervised extension processes, bounded redacted logs and multiple independent **instances** of one extension. Chavanni core still never spawns extensions and never holds their local secret environment; **Settings → Connections** remains authoritative for scopes, trust, PAN limits, non-secret settings, actions and approvals. Automatic checks stay extension-owned and off by default (`auto_check_minutes = 0`); custom marketplaces require explicit trust confirmation before third-party code can run. Every extension also works standalone with the same `chavanni/1` contract and no runner.

## Connections and tokens

**Settings → Connections** is one list of everything holding a token: AI agents on `/mcp`, extensions and scripts. You choose the scopes it gets, its trust level, optional PAN limit, expiry, expected call interval, settings and actions. Tokens are shown once; revoke a token or the whole extension any time. Restoring a backup pauses all tokens until you resume them.

Every extension API call sends:

```http
Authorization: Bearer chv_...
Chavanni-Contract: chavanni/1
Chavanni-Extension: <instance-id>/<version>
```

A manifest's `id` is the extension **type**; each connection is an **instance** with its own
server-allocated id (the first is the type id, additional ones are `<type>-2`, `<type>-3`, …),
token, scopes, PAN limit, settings, receipts and history. In Connections, **Add instance** creates
another independent copy with its own setup snippet (`CHAVANNI_URL`, `CHAVANNI_EXTENSION_ID`,
`CHAVANNI_TOKEN`); use the instance id in `Chavanni-Extension`. Updating a manifest applies to all
instances of that type; new scopes wait for approval per instance.

Scopes: `read:holdings`, `read:instruments.held` (no quantities), `read:prices`, `read:events`, `read:tax`, `read:reconcile`, `read:jobs`, `submit:files`, `submit:statements`, `propose:corporate_action`, `propose:account_link`, `propose:isin_map`, `publish:reports` (`read:*` covers all read scopes). A newer manifest version requesting extra scopes leaves them off until you approve them again.

Trust levels: **Review everything** (default), **Auto-apply clean files** (known parser, account identified, no conflicts or duplicates/passwords; change sets always need a human) and **Never auto-apply**.

## Doors

| Door | Endpoints | Notes |
| --- | --- | --- |
| 1 · Read | `GET/POST /api/ext/read/{tool}`, `GET /api/ext/read/instruments.held`, `GET /api/ext/read/prices` | Same data as the MCP read tools, PAN-scoped |
| 2 · Ingest | `POST /api/ext/files`, `POST /api/ext/statements` | Durable staging before the receipt, retry key + file-hash dedup, background parse, 4xx/limits reported in the receipt and To review |
| 3 · Change | `POST /api/ext/changes` | Typed operations (`corporate_action`, `account_link`, `isin_map`) simulated on a scratch transaction, evidence checked word for word, optional owner choice, stale previews blocked until refreshed, applied/undone as one unit |
| 4 · Show | `POST /api/ext/reports`, `GET /api/extension-cards`, `POST /api/extension-cards/{id}/dismiss` | Declarative cards, tables and notes; no extension JavaScript |
| Receipts | `GET/DELETE /api/ext/receipts/{id}` | Status: `received`, `staged`, `needs_review`, `applied`, `rejected`, `failed`, `expired`, `withdrawn`, `undone`; optional `expires_at`, `supersedes` |
| Events | `GET /api/ext/events?after=<cursor>` | `file.*`, `import.*`, `change.*`, `settings.changed`, `reconcile.mismatch`, `action.*`, filtered by the token's scopes |
| Settings | `GET /api/ext/settings` | Non-secret values only; inputs come from the manifest schema |
| Actions | `GET /api/ext/actions/next?wait=30` long poll, then `POST /api/ext/actions/{id}/progress` and `/result` with the task token | Pull-based so extensions work behind NAT and Chavanni never calls an extension URL. Offline actions follow the manifest (`disable` or `queue`); a claim has a timeout and a lost claim becomes a visible failed invocation, never re-run |
| Schema | `GET /api/ext/schema/statement` | Standard statement JSON Schema v1, also at [docs/schemas/statement-v1.json](schemas/statement-v1.json) |

The OpenAPI document (`chavanni export-openapi --output openapi.json`) lists every endpoint.

## Standard statement JSON

Outside converters produce `format: "chavanni-statement"`, `version: 1`: `accounts`, `instruments`, `events`, `snapshots`, optional `producer` and `source_kind`. Decimals are strings and dates are `YYYY-MM-DD`. Schema: [statement-v1.json](schemas/statement-v1.json). It goes through the same validation, account matching, duplicate, conflict and preview flow as a built-in file.

## Manifest

`chavanni-extension.toml` declares `id`, `version`, `contract = "chavanni/1"`, `[scopes]`, optional `[settings]` (flat schema of non-secret fields), `[limits]` and `[[actions]]` (`id`, `label`, `when_offline = "disable" | "queue"`). See [extension-manifest.schema.json](schemas/extension-manifest.schema.json). Secrets never go in settings; they stay in the extension's own environment.

## Inbox → To review

Imports and extensions share one queue. Statements open in the existing preview; change sets show per-account before → after, verified/unverified evidence quotes, hand-entry warnings and any required owner choice. Clean items can be approved in bulk; rejected/expired/undone outcomes stay in history, and applied changes undo as one unit.

## AI agents over MCP

The same contract is available as MCP tools: the 13 read tools plus `submit_statement`, `propose_change` and `publish_report`. Agents are extensions: give a token the scopes it needs, and everything it submits goes through To review. Example prompts:

- "Read this unfamiliar CSV, suggest a column mapping, and send the parsed rows as a statement for review."
- "Explain this Reconcile mismatch as a note on that holding."
- "Turn this one-off PDF into a standard statement JSON and submit it."
- "Read this demerger filing for the cost split and propose a corporate action."
