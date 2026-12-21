-- Extension instances (issue #204 follow-up): one manifest type can back several independent
-- connections (for example two mailboxes). extensions.id stays the instance/token identity;
-- type_id is the manifest id shared by instances.

ALTER TABLE extensions ADD COLUMN type_id TEXT NOT NULL DEFAULT '';

UPDATE extensions
SET type_id = COALESCE(
    NULLIF(json_extract(CASE WHEN json_valid(manifest_json) THEN manifest_json ELSE '{}' END, '$.id'), ''),
    id
);

-- Before type_id existed the extension header could overwrite version; restore manifest versions.
UPDATE extensions
SET version = CAST(json_extract(manifest_json, '$.version') AS TEXT)
WHERE json_valid(manifest_json)
  AND manifest_json != '{}'
  AND json_extract(manifest_json, '$.version') IS NOT NULL
  AND CAST(json_extract(manifest_json, '$.version') AS TEXT) != '';

CREATE INDEX idx_extensions_type_id ON extensions(type_id);
