-- Extension contract (issue #204/#2): scoped extension tokens, durable staging and review queue,
-- receipts, change sets, rendered reports, events and pull-based action invocations.

ALTER TABLE mcp_tokens ADD COLUMN paused_at TEXT;

CREATE TABLE extensions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '0.1.0',
    contract_version TEXT NOT NULL DEFAULT 'chavanni/1',
    manifest_json TEXT NOT NULL DEFAULT '{}',
    requested_scopes TEXT NOT NULL DEFAULT '[]',
    scopes TEXT NOT NULL DEFAULT '[]',
    trust_level TEXT NOT NULL DEFAULT 'review'
        CHECK (trust_level IN ('review', 'auto_clean', 'never_auto')),
    settings_schema TEXT NOT NULL DEFAULT '{}',
    settings_values TEXT NOT NULL DEFAULT '{}',
    actions_json TEXT NOT NULL DEFAULT '[]',
    limits_json TEXT NOT NULL DEFAULT '{}',
    expected_interval_hours INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_seen_at TEXT,
    last_polled_at TEXT,
    paused_at TEXT,
    revoked_at TEXT
) STRICT;

CREATE TABLE extension_tokens (
    id INTEGER PRIMARY KEY,
    extension_id TEXT NOT NULL REFERENCES extensions(id),
    label TEXT NOT NULL,
    token_prefix TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    last_used_at TEXT,
    expires_at TEXT,
    revoked_at TEXT,
    paused_at TEXT,
    allowed_pan_ids TEXT,
    legacy_mcp_token_id INTEGER
) STRICT;

CREATE TABLE ext_staged_files (
    sha256 TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    content_type TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE review_items (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('statement', 'change_set')),
    status TEXT NOT NULL CHECK (
        status IN ('needs_review', 'needs_info', 'failed', 'applied', 'rejected', 'expired',
                   'withdrawn', 'undone', 'recovery')
    ),
    origin TEXT NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'extension')),
    extension_id TEXT,
    receipt_id TEXT,
    filename TEXT,
    sha256 TEXT,
    source_kind TEXT,
    summary TEXT NOT NULL DEFAULT '{}',
    staged_path TEXT,
    review_state TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decided_at TEXT
) STRICT;

CREATE TABLE ext_receipts (
    id TEXT PRIMARY KEY,
    extension_id TEXT NOT NULL REFERENCES extensions(id),
    kind TEXT NOT NULL CHECK (kind IN ('file', 'statement', 'change', 'report')),
    retry_key TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('received', 'staged', 'needs_review', 'applied', 'rejected', 'failed',
                   'expired', 'withdrawn', 'undone')
    ),
    status_detail TEXT NOT NULL DEFAULT '',
    error TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT,
    supersedes TEXT,
    superseded_by TEXT,
    review_id INTEGER,
    UNIQUE (extension_id, retry_key)
) STRICT;

CREATE TABLE change_sets (
    id INTEGER PRIMARY KEY,
    extension_id TEXT NOT NULL,
    receipt_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('needs_review', 'applied', 'rejected', 'expired', 'withdrawn', 'undone', 'failed')
    ),
    evidence TEXT NOT NULL DEFAULT '{}',
    operations TEXT NOT NULL DEFAULT '[]',
    owner_choice TEXT,
    owner_choice_value TEXT,
    preview TEXT NOT NULL DEFAULT '{}',
    preview_generation TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decided_at TEXT,
    applied_at TEXT,
    applied_ids TEXT NOT NULL DEFAULT '{}'
) STRICT;

CREATE TABLE ext_reports (
    id INTEGER PRIMARY KEY,
    extension_id TEXT NOT NULL,
    receipt_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('card', 'table', 'note')),
    title TEXT NOT NULL,
    body TEXT,
    payload TEXT NOT NULL DEFAULT '{}',
    attach_type TEXT NOT NULL CHECK (attach_type IN ('holding', 'account', 'page', 'reconcile')),
    attach_id TEXT,
    source_url TEXT,
    source_name TEXT,
    as_of TEXT,
    expires_at TEXT,
    link_receipt_id TEXT,
    created_at TEXT NOT NULL,
    dismissed_at TEXT
) STRICT;

CREATE TABLE ext_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    extension_id TEXT,
    payload TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE ext_action_invocations (
    id TEXT PRIMARY KEY,
    extension_id TEXT NOT NULL,
    action_id TEXT NOT NULL,
    parameters TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL CHECK (
        status IN ('queued', 'claimed', 'done', 'failed', 'expired', 'cancelled')
    ),
    summary TEXT,
    progress TEXT NOT NULL DEFAULT '{}',
    receipt_ids TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT,
    claimed_at TEXT,
    claim_expires_at TEXT,
    completed_at TEXT
) STRICT;

CREATE TABLE ext_task_tokens (
    id INTEGER PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    token_prefix TEXT NOT NULL,
    extension_id TEXT NOT NULL,
    invocation_id TEXT NOT NULL,
    scopes TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
) STRICT;

CREATE INDEX idx_extension_tokens_prefix ON extension_tokens(token_prefix);
CREATE INDEX idx_ext_receipts_extension ON ext_receipts(extension_id, created_at);
CREATE INDEX idx_review_items_status ON review_items(status, created_at);
CREATE INDEX idx_review_items_sha ON review_items(sha256);
CREATE INDEX idx_change_sets_status ON change_sets(status);
CREATE INDEX idx_ext_reports_attach ON ext_reports(attach_type, attach_id);
CREATE INDEX idx_ext_events_extension ON ext_events(extension_id, seq);
CREATE INDEX idx_ext_invocations_extension ON ext_action_invocations(extension_id, status);
CREATE INDEX idx_ext_task_tokens_prefix ON ext_task_tokens(token_prefix);

-- Copy existing read-only MCP tokens into extension tokens (read:* scope, same PAN limit).
INSERT INTO extensions (
    id, name, version, contract_version, requested_scopes, scopes, trust_level,
    manifest_json, settings_schema, settings_values, actions_json, limits_json,
    created_at, updated_at, last_seen_at, revoked_at
)
SELECT
    'legacy-mcp-' || id,
    label,
    '0.1.0',
    'chavanni/1',
    '["read:*"]',
    '["read:*"]',
    'review',
    '{}',
    '{}',
    '{}',
    '[]',
    '{}',
    created_at,
    created_at,
    last_used_at,
    revoked_at
FROM mcp_tokens;

INSERT INTO extension_tokens (
    extension_id, label, token_prefix, token_hash, created_at, last_used_at,
    expires_at, revoked_at, paused_at, allowed_pan_ids, legacy_mcp_token_id
)
SELECT
    'legacy-mcp-' || id,
    label,
    token_prefix,
    token_hash,
    created_at,
    last_used_at,
    expires_at,
    revoked_at,
    paused_at,
    allowed_pan_ids,
    id
FROM mcp_tokens;
