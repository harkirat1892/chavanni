import { describe, expect, it } from "vitest";
import { connectionKind, type ExtensionDto } from "./extensions";

function extension(overrides: Partial<ExtensionDto>): ExtensionDto {
  return {
    id: "ext",
    type_id: "ext",
    name: "Ext",
    version: "0.1.0",
    contract_version: "chavanni/1",
    manifest: { id: "ext" },
    requested_scopes: ["read:holdings"],
    scopes: ["read:holdings"],
    pending_scopes: [],
    trust_level: "review",
    settings_schema: {},
    settings_values: {},
    actions: [],
    limits: {},
    expected_interval_hours: null,
    created_at: new Date(0).toISOString(),
    updated_at: new Date(0).toISOString(),
    last_seen_at: null,
    last_polled_at: null,
    online: false,
    paused_at: null,
    revoked_at: null,
    tokens: [],
    quiet: false,
    invocations: [],
    recent_activity: [],
    ...overrides,
  };
}

describe("connectionKind", () => {
  it("separates legacy MCP records, read-only assistants, scripts and extensions", () => {
    expect(connectionKind(extension({ id: "legacy-mcp-1", type_id: "legacy-mcp-1", manifest: {} }))).toBe("assistant");
    expect(
      connectionKind(
        extension({
          id: "assistant-1",
          type_id: "assistant-1",
          manifest: {},
          requested_scopes: ["read:holdings", "read:tax"],
          scopes: ["read:holdings", "read:tax"],
        })
      )
    ).toBe("assistant");
    expect(
      connectionKind(
        extension({
          id: "script-1",
          type_id: "script-1",
          manifest: {},
          requested_scopes: ["submit:files"],
          scopes: ["submit:files"],
        })
      )
    ).toBe("script");
    expect(connectionKind(extension({ id: "mail-fetcher", type_id: "mail-fetcher" }))).toBe("extension");
    expect(connectionKind(extension({ id: "mail-fetcher-2", type_id: "mail-fetcher" }))).toBe("extension");
  });
});
