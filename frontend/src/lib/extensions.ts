import React from "react";

export interface ExtensionTokenDto {
  id: number;
  extension_id: string;
  label: string;
  token_prefix: string;
  created_at: string;
  last_used_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  paused_at: string | null;
  allowed_pan_ids: string[] | null;
}

export interface ExtensionActionDto {
  id: string;
  label: string;
  when_offline: "disable" | "queue" | string;
  parameters?: Record<string, unknown>;
  scopes?: string[];
}

export interface ExtensionSettingProperty {
  type: "string" | "number" | "integer" | "boolean" | "list" | "enum" | "text" | string;
  default?: unknown;
  description?: string;
  values?: unknown[];
  enum?: unknown[];
}

export interface ExtensionSettingsSchema {
  type?: string;
  properties?: Record<string, ExtensionSettingProperty>;
  required?: string[];
}

export interface ExtensionInvocationDto {
  id: string;
  extension_id: string;
  action_id: string;
  parameters: Record<string, unknown>;
  status: "queued" | "claimed" | "done" | "failed" | "expired" | "cancelled" | string;
  summary: string | null;
  progress: { message?: string; percent?: number; stage?: string };
  receipt_ids: string[];
  error: string | null;
  created_at: string;
  updated_at: string;
  expires_at: string | null;
  claimed_at: string | null;
  claim_expires_at: string | null;
  completed_at: string | null;
}

export interface ExtensionActivityDto {
  receipt_id: string;
  kind: string;
  status: string;
  detail: string;
  created_at: string;
  updated_at: string;
}

export interface ExtensionDto {
  id: string;
  type_id: string;
  name: string;
  version: string;
  contract_version: string;
  manifest: Record<string, unknown>;
  requested_scopes: string[];
  scopes: string[];
  pending_scopes: string[];
  trust_level: "review" | "auto_clean" | "never_auto" | string;
  settings_schema: ExtensionSettingsSchema;
  settings_values: Record<string, unknown>;
  actions: ExtensionActionDto[];
  limits: Record<string, unknown>;
  expected_interval_hours: number | null;
  created_at: string;
  updated_at: string;
  last_seen_at: string | null;
  last_polled_at: string | null;
  online: boolean;
  paused_at: string | null;
  revoked_at: string | null;
  tokens: ExtensionTokenDto[];
  quiet: boolean;
  invocations: ExtensionInvocationDto[];
  recent_activity: ExtensionActivityDto[];
}

export interface ExtensionsListResponse {
  extensions: ExtensionDto[];
  pending_count: number;
}

export interface ExtensionCreatedResponse {
  extension: ExtensionDto;
  token_id: number;
  token: string;
  token_prefix: string;
  expires_at: string | null;
}

export interface ManifestPreviewResponse {
  id: string;
  version: string;
  contract: string;
  requires: string[];
  scopes: string[];
  settings: ExtensionSettingsSchema;
  actions: ExtensionActionDto[];
  limits: Record<string, unknown>;
}

export interface ManifestDiffBucket {
  added: string[];
  removed: string[];
}

export interface ManifestUpdateDiff {
  contract: { from: string; to: string } | null;
  requires: ManifestDiffBucket;
  scopes: ManifestDiffBucket;
  settings: ManifestDiffBucket & {
    type_changed: string[];
    changed: string[];
    required_added: string[];
    required_removed: string[];
  };
  actions: ManifestDiffBucket & { changed: string[] };
  limits: { changed: string[] };
  other_changed: string[];
}

export interface ManifestUpdatePreviewResponse extends ManifestPreviewResponse {
  current_version: string;
  manifest_sha256: string;
  current_manifest_sha256: string;
  changed: boolean;
  diff: ManifestUpdateDiff;
  warnings: string[];
}

export interface ReviewEvidenceQuote {
  text: string;
  document: string | null;
  verified: boolean;
}

export interface ReviewEvidence {
  source_url?: string | null;
  source_name?: string | null;
  documents?: Array<{ name: string; chars: number }>;
  quotes?: ReviewEvidenceQuote[];
  producers?: Array<{ id: string; version: string; name?: string }>;
}

export interface ChangePreviewAccount {
  account_id: number;
  account_label: string;
  instrument_id: number;
  instrument_name: string;
  isin: string | null;
  units_before: string;
  units_after: string;
  cost_before: string;
  cost_after: string;
}

export interface ChangePreviewWarning {
  account_id: number;
  instrument_id: number;
  message: string;
}

export interface OwnerChoiceSpec {
  id: string;
  prompt: string;
  options: Array<{ value: string; label: string }>;
}

export interface ChangeInfo {
  change_set_id: number;
  status: string;
  operations: Array<Record<string, unknown>>;
  evidence: ReviewEvidence;
  owner_choice: OwnerChoiceSpec | null;
  owner_choice_value: string | null;
  requires_choice: boolean;
  stale: boolean;
  preview: {
    accounts?: ChangePreviewAccount[];
    warnings?: ChangePreviewWarning[];
    requires_choice?: boolean;
    owner_choice?: OwnerChoiceSpec;
    evidence_quotes?: ReviewEvidenceQuote[];
  };
  preview_generation: string;
  preview_revision: string;
  applied_ids: Record<string, unknown>;
}

export interface ReviewItemDto {
  id: number;
  kind: "statement" | "change_set" | string;
  status:
    | "needs_review"
    | "needs_info"
    | "failed"
    | "applied"
    | "rejected"
    | "expired"
    | "withdrawn"
    | "undone"
    | "recovery"
    | string;
  origin: "manual" | "extension" | string;
  extension_id: string | null;
  extension_name: string;
  extension_revoked: boolean;
  receipt_id: string | null;
  filename: string | null;
  sha256: string | null;
  source_kind: string | null;
  summary: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  decided_at: string | null;
  change: ChangeInfo | null;
}

export interface ReviewListResponse {
  items: ReviewItemDto[];
  pending_count: number;
}

export interface ExtensionCardDto {
  id: number;
  extension_id: string;
  receipt_id: string;
  kind: "card" | "table" | "note" | string;
  title: string;
  body: string | null;
  payload: Record<string, unknown>;
  attach_type: string;
  attach_id: string | null;
  source_url: string | null;
  source_name: string | null;
  as_of: string | null;
  expires_at: string | null;
  link_receipt_id: string | null;
  created_at: string;
  dismissed_at: string | null;
  extension_name: string;
  review_id: number | null;
}

const SCOPE_LABELS: Record<string, string> = {
  "read:*": "Read all portfolio data",
  "read:holdings": "Read holdings and lots",
  "read:instruments.held": "Read held instruments (no quantities)",
  "read:prices": "Read stored daily prices",
  "read:events": "Read ledger events",
  "read:tax": "Read tax estimates",
  "read:reconcile": "Read reconcile checks",
  "read:jobs": "Read sync job status",
  "submit:files": "Submit statement files",
  "submit:statements": "Submit standard statements",
  "submit:*": "Submit files and statements",
  "propose:corporate_action": "Propose corporate actions",
  "propose:account_link": "Propose account links",
  "propose:isin_map": "Propose ISIN maps",
  "publish:reports": "Publish cards, tables and notes",
};

export function scopeLabel(scope: string): string {
  return SCOPE_LABELS[scope] || scope;
}

export const TRUST_LEVELS: Array<{ value: string; label: string; hint: string }> = [
  {
    value: "review",
    label: "Review everything",
    hint: "Every file and change waits in Inbox → To review.",
  },
  {
    value: "auto_clean",
    label: "Auto-apply clean files",
    hint: "Clean statements from known parsers commit without a prompt; files with questions, conflicts or passwords still wait in To review.",
  },
  {
    value: "never_auto",
    label: "Never auto-apply",
    hint: "Always wait for you in To review, even for clean files.",
  },
];

export function trustLabel(value: string): string {
  return TRUST_LEVELS.find((t) => t.value === value)?.label || value;
}

export const ALL_SCOPES = [
  "read:holdings",
  "read:instruments.held",
  "read:prices",
  "read:events",
  "read:tax",
  "read:reconcile",
  "read:jobs",
  "submit:files",
  "submit:statements",
  "propose:corporate_action",
  "propose:account_link",
  "propose:isin_map",
  "publish:reports",
];

export function statementSummaryText(summary: Record<string, unknown>): string {
  const status = String(summary.parse_status || "");
  if (status === "needs_password") return "Needs the statement password before it can be read.";
  if (status === "failed") return String(summary.error || "Could not read this statement.");
  if (status === "recovery") return String(summary.error || "The staged file is missing.");
  if (status === "pending") return "Waiting to be read…";
  const parts: string[] = [];
  const newCount = Number(summary.new_count || 0);
  parts.push(`${newCount} new row${newCount === 1 ? "" : "s"}`);
  const dups = Number(summary.duplicate_count || 0);
  if (dups > 0) parts.push(`${dups} duplicate${dups === 1 ? "" : "s"}`);
  const conflicts = Number(summary.conflict_count || 0);
  if (conflicts > 0) parts.push(`${conflicts} conflict${conflicts === 1 ? "" : "s"}`);
  const questions = Number(summary.question_count || 0);
  if (questions > 0) parts.push(`${questions} question${questions === 1 ? "" : "s"}`);
  if (String(summary.error || "")) return String(summary.error);
  return parts.join(" · ");
}

function instrumentName(change: ChangeInfo | null | undefined, id: unknown): string {
  const numeric = Number(id);
  const account = (change?.preview?.accounts ?? []).find((a) => a.instrument_id === numeric);
  return account?.instrument_name || (Number.isFinite(numeric) ? `holding #${numeric}` : "holding");
}

function knownInstrumentName(change: ChangeInfo | null | undefined, id: unknown): string | null {
  const numeric = Number(id);
  const account = (change?.preview?.accounts ?? []).find((a) => a.instrument_id === numeric);
  return account?.instrument_name || null;
}

export function operationSummary(op: Record<string, unknown>, change?: ChangeInfo | null): string {
  const kind = String(op.kind || "");
  if (kind === "account_link") {
    const target = op.target_kind ? String(op.target_kind) : "link";
    const targetId = op.holds_in_account_id ?? op.instrument_id;
    return targetId
      ? `Link account #${op.account_id} to ${target} #${targetId}`
      : `Link account #${op.account_id} (${target})`;
  }
  if (kind === "corporate_action") {
    const rawKind = String(op.action_kind || "");
    const upperKind = rawKind.toUpperCase();
    const chooser = upperKind === "$CHOICE" || upperKind === "OWNER_CHOICE";
    const plain = rawKind.replace(/_/g, " ").toLowerCase();
    const actionKind = chooser
      ? "Split or bonus"
      : plain
      ? plain.charAt(0).toUpperCase() + plain.slice(1)
      : "Corporate action";
    const num = op.ratio_num ?? "1";
    const den = op.ratio_den ?? "1";
    const ratio =
      upperKind && upperKind !== "ISIN_CHANGE" && !chooser ? ` ${num}:${den}` : "";
    const extra = op.new_isin ? ` → ${op.new_isin}` : "";
    const name = chooser
      ? knownInstrumentName(change, op.instrument_id) || "this holding"
      : instrumentName(change, op.instrument_id);
    const fall = chooser ? ` (price fell ${num}:${den})` : "";
    return `${actionKind}${ratio} on ${name}${extra}${fall} (ex ${op.ex_date || "?"})`;
  }
  if (kind === "isin_map") {
    return `Map ${instrumentName(change, op.old_instrument_id ?? op.instrument_id)} to ISIN ${op.new_isin} (from ${op.ex_date || "?"})`;
  }
  return kind || "Change";
}

export function changeTitle(change: ChangeInfo): string {
  const ops = change.operations || [];
  if (ops.length === 0) return "Change proposal";
  const firstKind = String(ops[0].action_kind || "").toUpperCase();
  if (ops.length === 1 && (firstKind === "$CHOICE" || firstKind === "OWNER_CHOICE")) {
    const name = knownInstrumentName(change, ops[0].instrument_id);
    return name ? `Split or bonus? — ${name}` : "Split or bonus?";
  }
  const first = operationSummary(ops[0], change);
  if (ops.length === 1) return first;
  return `${first} + ${ops.length - 1} more`;
}

export function changeStatusLabel(status: string): string {
  switch (status) {
    case "needs_review":
      return "To review";
    case "applied":
      return "Applied";
    case "rejected":
      return "Rejected";
    case "withdrawn":
      return "Withdrawn";
    case "expired":
      return "Expired";
    case "undone":
      return "Undone";
    case "failed":
      return "Failed";
    default:
      return status;
  }
}

export function reviewStatusLabel(status: string): string {
  switch (status) {
    case "needs_review":
      return "To review";
    case "needs_info":
      return "Needs an answer";
    case "failed":
      return "Failed";
    case "recovery":
      return "Recovery";
    case "applied":
      return "Applied";
    case "rejected":
      return "Rejected";
    case "withdrawn":
      return "Withdrawn";
    case "expired":
      return "Expired";
    case "undone":
      return "Undone";
    default:
      return status;
  }
}

export function formatDecimalText(value: unknown): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value ?? "");
  const fixed = n.toFixed(4).replace(/\.?0+$/, "");
  return fixed || "0";
}

/** Open the Inbox → To review tab (optionally focusing one item) from any screen. */
export const OpenInboxReviewContext = React.createContext<(reviewId?: number | null) => void>(
  () => {}
);

export type ConnectionKind = "extension" | "script" | "assistant";

/** Classify a Connections record for grouping in the owner UI without changing its API shape. */
export function connectionKind(ext: ExtensionDto): ConnectionKind {
  const id = String(ext.id || "");
  const manifest = (ext.manifest || {}) as Record<string, unknown>;
  const hasManifest = Object.keys(manifest).length > 0;
  if (id.startsWith("legacy-mcp-")) return "assistant";
  if (
    !hasManifest &&
    (ext.actions?.length ?? 0) === 0 &&
    Object.keys(ext.settings_schema?.properties || {}).length === 0 &&
    (ext.requested_scopes?.length ?? 0) > 0 &&
    ext.requested_scopes.every((scope) => scope.startsWith("read:"))
  ) {
    return "assistant";
  }
  return ext.type_id && ext.type_id !== ext.id ? "extension" : hasManifest ? "extension" : "script";
}
