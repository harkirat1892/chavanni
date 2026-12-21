-- Extension manifest update support: keep submitted TOML and archive replaced manifests.
-- Old manifests are archived before type-wide updates so the owner can inspect/download them.

ALTER TABLE extensions ADD COLUMN manifest_toml TEXT;

CREATE TABLE extension_manifest_history (
    id INTEGER PRIMARY KEY,
    extension_id TEXT NOT NULL,
    type_id TEXT NOT NULL,
    version TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    manifest_toml TEXT,
    manifest_sha256 TEXT NOT NULL,
    archived_at TEXT NOT NULL,
    replaced_by_version TEXT
) STRICT;

CREATE INDEX idx_extension_manifest_history_type
    ON extension_manifest_history(type_id, id);
