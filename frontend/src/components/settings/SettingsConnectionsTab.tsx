import {
  Check,
  Copy,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Trash2,
  Upload,
} from "lucide-react";
import React, { useContext, useEffect, useMemo, useRef, useState } from "react";
import type { components } from "../../api/schema";
import {
  ALL_SCOPES,
  OpenInboxReviewContext,
  TRUST_LEVELS,
  scopeLabel,
  trustLabel,
  type ExtensionActionDto,
  type ExtensionCreatedResponse,
  type ExtensionDto,
  type ExtensionSettingProperty,
  type ExtensionSettingsSchema,
  type ManifestPreviewResponse,
} from "../../lib/extensions";
import { formatIst, formatIstDate } from "../../lib/istDate";
import { maskPanText } from "../../lib/pan";
import { ToggleSwitch } from "../common/ToggleSwitch";
import { SettingsMcpConfig } from "./SettingsMcpConfig";

type SettingsSummaryResponse = components["schemas"]["SettingsSummaryResponse"];
type PanDto = components["schemas"]["PanDto"];

const inputCls =
  "px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface)] text-[12.5px] text-[var(--cv-ink)] min-w-0";
const btnPrimary =
  "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[2px] bg-[var(--cv-accent)] hover:bg-[var(--cv-accent-hover)] text-[var(--cv-accent-ink)] text-[12.5px] font-semibold disabled:opacity-50";
const btnNeutral =
  "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface-raised)] text-[12.5px] font-semibold hover:border-[var(--cv-accent)] disabled:opacity-50";

function useCopy() {
  const [copied, setCopied] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const copy = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(key);
      setFailed(null);
      window.setTimeout(() => setCopied((cur) => (cur === key ? null : cur)), 1500);
    } catch {
      setCopied(null);
      setFailed(key);
    }
  };
  return { copied, failed, copy };
}

function TokenBox({
  token,
  expiresAt,
  label,
  copyKey,
  extensionId,
}: {
  token: string;
  expiresAt?: string | null;
  label: string;
  copyKey: string;
  extensionId?: string;
}) {
  const setupText = extensionId
    ? `export CHAVANNI_URL="${typeof window !== "undefined" ? window.location.origin : "http://localhost:8765"}"\nexport CHAVANNI_EXTENSION_ID="${extensionId}"\nexport CHAVANNI_TOKEN="${token}"`
    : "";
  const { copied, failed, copy } = useCopy();
  return (
    <div className="p-3.5 rounded-[2px] border border-[var(--cv-gain)] bg-[var(--cv-gain-soft)] space-y-2">
      <div className="flex items-center justify-between gap-2 text-[12px] font-semibold text-[var(--cv-gain)]">
        <span className="flex items-center gap-1.5">
          <ShieldCheck className="w-4 h-4" aria-hidden="true" />
          {label}
        </span>
        <button
          type="button"
          onClick={() => void copy(copyKey, token)}
          className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-[2px] border border-[var(--cv-gain)] bg-[var(--cv-surface-raised)] text-[var(--cv-ink)]"
        >
          {copied === copyKey ? (
            <Check className="w-3 h-3 text-[var(--cv-gain)]" aria-hidden="true" />
          ) : (
            <Copy className="w-3 h-3" aria-hidden="true" />
          )}
          <span>{copied === copyKey ? "Copied" : "Copy"}</span>
        </button>
      </div>
      {failed === copyKey && (
        <p role="status" className="text-[11px] text-[var(--cv-warning)]">
          Couldn&apos;t copy automatically — select the token and copy it by hand.
        </p>
      )}
      <div className="font-mono-code text-[13px] p-2.5 rounded-[2px] bg-[var(--cv-surface-raised)] border border-[var(--cv-rule)] select-all break-all">
        {token}
      </div>
      <div className="text-[12px] text-[var(--cv-ink-muted)]">
        Copy it now; it is shown once. {expiresAt ? `Expires ${formatIstDate(expiresAt)}.` : "Never expires."}
      </div>
      {setupText && (
        <div className="space-y-1 pt-1 border-t border-[var(--cv-gain)]/30">
          <div className="text-[11.5px] text-[var(--cv-ink-muted)]">
            Runner/CLI setup (paste into the extension's environment or runner instance):
          </div>
          <pre className="font-mono-code text-[11px] p-2 rounded-[2px] bg-[var(--cv-surface-raised)] border border-[var(--cv-rule)] overflow-x-auto select-all">
            {setupText}
          </pre>
          <button
            type="button"
            onClick={() => void copy(`${copyKey}-env`, setupText)}
            className="inline-flex items-center gap-1 text-[11.5px] text-[var(--cv-accent)] hover:underline"
          >
            {copied === `${copyKey}-env` ? "Copied setup" : "Copy runner setup"}
          </button>
        </div>
      )}
    </div>
  );
}

function SettingField({
  name,
  spec,
  value,
  onChange,
  disabled,
}: {
  name: string;
  spec: ExtensionSettingProperty;
  value: unknown;
  onChange: (next: unknown) => void;
  disabled?: boolean;
}) {
  const id = `ext-setting-${name}`;
  const label = name.replace(/_/g, " ");
  const help = spec.description ? (
    <span className="block text-[11px] text-[var(--cv-ink-muted)]">{spec.description}</span>
  ) : null;
  const type = spec.type || "string";
  if (type === "boolean") {
    return (
      <label htmlFor={id} className="flex items-start gap-2 text-[12.5px]">
        <input
          id={id}
          type="checkbox"
          className="mt-0.5 h-6 w-6 shrink-0"
          checked={!!value}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
        />
        <span>
          {label}
          {help}
        </span>
      </label>
    );
  }
  if (type === "enum") {
    const values = (spec.values ?? spec.enum ?? []) as unknown[];
    return (
      <label htmlFor={id} className="block text-[12.5px]">
        <span className="block font-semibold mb-0.5">{label}</span>
        <select
          id={id}
          className={`${inputCls} w-full sm:w-auto`}
          disabled={disabled}
          value={String(value ?? spec.default ?? "")}
          onChange={(e) => onChange(e.target.value)}
        >
          {values.map((v) => (
            <option key={String(v)} value={String(v)}>
              {String(v)}
            </option>
          ))}
        </select>
        {help}
      </label>
    );
  }
  if (type === "list") {
    const text = Array.isArray(value)
      ? value.map(String).join(", ")
      : typeof value === "string"
      ? value
      : "";
    return (
      <label htmlFor={id} className="block text-[12.5px]">
        <span className="block font-semibold mb-0.5">{label} (comma separated)</span>
        <input
          id={id}
          type="text"
          className={`${inputCls} w-full`}
          disabled={disabled}
          value={text}
          onChange={(e) =>
            onChange(
              e.target.value
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean)
            )
          }
        />
        {help}
      </label>
    );
  }
  const isNumber = type === "number" || type === "integer";
  return (
    <label htmlFor={id} className="block text-[12.5px]">
      <span className="block font-semibold mb-0.5">{label}</span>
      <input
        id={id}
        type={isNumber ? "number" : "text"}
        step={type === "integer" ? 1 : undefined}
        className={`${inputCls} w-full sm:w-[280px]`}
        disabled={disabled}
        value={value === undefined || value === null ? "" : String(value)}
        onChange={(e) => {
          const raw = e.target.value;
          if (isNumber) {
            if (raw === "") onChange("");
            else onChange(type === "integer" ? parseInt(raw, 10) : Number(raw));
          } else {
            onChange(raw);
          }
        }}
      />
      {help}
    </label>
  );
}

function ExtensionSettingsForm({
  ext,
  onSave,
}: {
  ext: ExtensionDto;
  onSave: (values: Record<string, unknown>) => Promise<void>;
}) {
  const schema: ExtensionSettingsSchema = ext.settings_schema || {};
  const props = schema.properties || {};
  const [draft, setDraft] = useState<Record<string, unknown>>(ext.settings_values || {});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    setDraft(ext.settings_values || {});
  }, [ext.id, ext.version, ext.settings_values]);
  const keys = Object.keys(props);
  if (keys.length === 0) return null;
  return (
    <div className="space-y-2">
      <div className="text-[12px] font-semibold">Extension settings</div>
      <div className="space-y-2">
        {keys.map((key) => (
          <SettingField
            key={key}
            name={key}
            spec={props[key]}
            value={draft[key]}
            disabled={busy || !!ext.revoked_at}
            onChange={(next) => setDraft((prev) => ({ ...prev, [key]: next }))}
          />
        ))}
      </div>
      <div className="flex items-center gap-2">
        <button
          type="button"
          disabled={busy || !!ext.revoked_at}
          onClick={async () => {
            setBusy(true);
            setMsg(null);
            try {
              await onSave(draft);
              setMsg("Saved.");
            } catch (err) {
              setMsg(err instanceof Error ? err.message : "Could not save settings.");
            } finally {
              setBusy(false);
            }
          }}
          className={btnNeutral}
        >
          Save settings
        </button>
        {msg && (
          <span role="status" className="text-[11.5px] text-[var(--cv-ink-muted)]">
            {msg}
          </span>
        )}
      </div>
    </div>
  );
}

function InvocationList({ ext }: { ext: ExtensionDto }) {
  const openReview = useContext(OpenInboxReviewContext);
  const list = ext.invocations || [];
  if (list.length === 0) return null;
  return (
    <div className="space-y-1.5">
      <div className="text-[12px] font-semibold">Recent actions</div>
      <ul className="space-y-1.5">
        {list.slice(0, 3).map((inv) => (
          <li
            key={inv.id}
            className="p-2 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] text-[11.5px] space-y-0.5"
          >
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
              <span className="font-semibold">{inv.action_id}</span>
              <span className="px-1.5 py-0.5 rounded-[2px] border border-[var(--cv-rule)] font-semibold">
                {inv.status}
              </span>
              <span className="text-[var(--cv-ink-muted)]">{formatIst(inv.created_at)}</span>
            </div>
            {inv.status === "claimed" && inv.progress?.message && (
              <div className="text-[var(--cv-ink-muted)]">
                {inv.progress.message}
                {typeof inv.progress.percent === "number" ? ` (${Math.round(inv.progress.percent)}%)` : ""}
              </div>
            )}
            {inv.summary && <div>{inv.summary}</div>}
            {inv.error && <div className="text-[var(--cv-warning)]">{inv.error}</div>}
            {inv.receipt_ids && inv.receipt_ids.length > 0 && (
              <button
                type="button"
                onClick={() => openReview(null)}
                className="text-[var(--cv-accent)] font-semibold hover:underline"
              >
                Open Inbox → To review ({inv.receipt_ids.length}) →
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ExtensionRow({
  ext,
  pans,
  instanceCount,
  onUpdate,
  onUpdateManifest,
  onResume,
  onRevoke,
  onRevokeToken,
  onInvokeAction,
  onAddInstance,
}: {
  ext: ExtensionDto;
  pans: PanDto[];
  instanceCount: number;
  onUpdate: (id: string, patch: Record<string, unknown>) => Promise<void>;
  onUpdateManifest: (id: string, manifestToml: string) => Promise<void>;
  onResume: (id: string) => Promise<void>;
  onRevoke: (id: string) => Promise<void>;
  onRevokeToken: (id: string, tokenId: number) => Promise<void>;
  onInvokeAction: (id: string, actionId: string) => Promise<void>;
  onAddInstance: (
    id: string,
    body: Record<string, unknown>
  ) => Promise<ExtensionCreatedResponse>;
}) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [confirmRevoke, setConfirmRevoke] = useState(false);
  const [showAddInstance, setShowAddInstance] = useState(false);
  const [instanceName, setInstanceName] = useState("");
  const [instanceScopes, setInstanceScopes] = useState<string[]>([]);
  const [instanceTrust, setInstanceTrust] = useState("review");
  const [instanceExpiry, setInstanceExpiry] = useState("");
  const [instancePanIds, setInstancePanIds] = useState<string[]>([]);
  const [instanceCreated, setInstanceCreated] = useState<ExtensionCreatedResponse | null>(null);
  const typeId = ext.type_id || ext.id;
  const [pendingScopes, setPendingScopes] = useState<string[]>(ext.pending_scopes || []);
  const [trust, setTrust] = useState(ext.trust_level);
  const [intervalDraft, setIntervalDraft] = useState(
    ext.expected_interval_hours ? String(ext.expected_interval_hours) : ""
  );
  const manifestInputRef = useRef<HTMLInputElement | null>(null);
  const activeTokens = ext.tokens.filter((t) => !t.revoked_at);
  const paused = !!ext.paused_at || activeTokens.some((t) => !!t.paused_at);

  useEffect(() => {
    setPendingScopes(ext.pending_scopes || []);
    setTrust(ext.trust_level);
    setIntervalDraft(ext.expected_interval_hours ? String(ext.expected_interval_hours) : "");
  }, [ext]);

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      await fn();
      if (label) setMsg(label);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };

  const status = ext.revoked_at
    ? "Revoked"
    : paused
    ? "Paused after restore"
    : ext.quiet
    ? "Quiet"
    : ext.actions.length > 0
    ? ext.online
      ? "Online"
      : "Offline"
    : ext.last_seen_at
    ? "Active"
    : "Waiting for first call";

  return (
    <article className="cv-card p-4 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <h3 className="text-[14px] font-semibold break-words">{ext.name}</h3>
            <span className="font-mono-code text-[11px] text-[var(--cv-ink-muted)]">
              {ext.id} · type {typeId} · v{ext.version}
            </span>
          </div>
          <div className="text-[11.5px] text-[var(--cv-ink-muted)] flex flex-wrap items-center gap-x-2 gap-y-0.5">
            <span
              className={`px-1.5 py-0.5 rounded-[2px] border font-semibold ${
                ext.revoked_at || paused || ext.quiet
                  ? "border-[var(--cv-warning)]/50 bg-[var(--cv-warning-soft)] text-[var(--cv-warning)]"
                  : ext.online && ext.actions.length > 0
                  ? "border-[var(--cv-gain)]/40 bg-[var(--cv-gain-soft)] text-[var(--cv-gain)]"
                  : "border-[var(--cv-rule)] bg-[var(--cv-surface-sunken)] text-[var(--cv-ink-muted)]"
              }`}
            >
              {status}
            </span>
            {ext.last_seen_at && <span>Last seen {formatIst(ext.last_seen_at)}</span>}
            {ext.last_polled_at && <span>Last poll {formatIst(ext.last_polled_at)}</span>}
            <span>{trustLabel(ext.trust_level)}</span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {paused && !ext.revoked_at && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void run("Tokens resumed.", () => onResume(ext.id))}
              className={btnPrimary}
            >
              <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
              Resume
            </button>
          )}
          {!ext.revoked_at && (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                if (!showAddInstance) {
                  setInstanceName("");
                  setInstanceScopes([...ext.scopes]);
                  setInstanceTrust("review");
                  setInstanceExpiry("");
                  setInstancePanIds([...(ext.tokens[0]?.allowed_pan_ids || [])]);
                }
                setShowAddInstance((v) => !v);
                setErr(null);
                setMsg(null);
              }}
              className={btnNeutral}
            >
              <Plus className="w-3.5 h-3.5" aria-hidden="true" />
              Add instance
            </button>
          )}
          {!ext.revoked_at &&
            (confirmRevoke ? (
              <>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void run("Extension revoked. Items already in To review stay there.", () =>
                      onRevoke(ext.id)
                    )
                  }
                  className="px-2.5 py-1.5 rounded-[2px] bg-[var(--cv-loss)] text-white text-[12px] font-semibold"
                >
                  Confirm revoke
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmRevoke(false)}
                  className="px-2 py-1.5 rounded-[2px] border border-[var(--cv-rule)] text-[12px]"
                >
                  Cancel
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => setConfirmRevoke(true)}
                className="inline-flex items-center gap-1 text-[12px] text-[var(--cv-loss)] font-semibold hover:underline"
              >
                <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                Revoke
              </button>
            ))}
        </div>
      </div>

      {paused && !ext.revoked_at && (
        <div className="p-2.5 rounded-[2px] border border-[var(--cv-warning)]/60 bg-[var(--cv-warning-soft)] text-[12px]">
          Your tokens paused after a restore. Check the scopes below, then press <strong>Resume</strong>{" "}
          to let this extension talk to Chavanni again.
        </div>
      )}

      {ext.revoked_at && (
        <div className="text-[12px] text-[var(--cv-ink-muted)]">
          Revoked {formatIstDate(ext.revoked_at)}. Review history stays available and pending
          items remain in Inbox → To review.
        </div>
      )}

      {showAddInstance && !ext.revoked_at && (
        <div className="p-2.5 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] space-y-2">
          <div className="text-[12px] font-semibold">
            Add another instance of type {typeId}
          </div>
          <p className="text-[11.5px] text-[var(--cv-ink-muted)]">
            Separate token, settings, PAN limits and local credentials; existing instances are
            unchanged.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <input
              aria-label={`New ${typeId} instance name`}
              value={instanceName}
              onChange={(e) => setInstanceName(e.target.value)}
              placeholder="e.g. Work Gmail"
              className={inputCls}
            />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <label className="block text-[12px]">
              <span className="block font-semibold mb-0.5">Trust level</span>
              <select
                aria-label="New instance trust level"
                value={instanceTrust}
                onChange={(e) => setInstanceTrust(e.target.value)}
                className={`${inputCls} w-full`}
              >
                {TRUST_LEVELS.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-[12px]">
              <span className="block font-semibold mb-0.5">Token expires</span>
              <select
                aria-label="New instance token expiry"
                value={instanceExpiry}
                onChange={(e) => setInstanceExpiry(e.target.value)}
                className={`${inputCls} w-full`}
              >
                <option value="30">in 30 days</option>
                <option value="90">in 90 days</option>
                <option value="365">in 1 year</option>
                <option value="">never</option>
              </select>
            </label>
          </div>
          <fieldset className="text-[12px]">
            <legend className="font-semibold mb-0.5">Approved scopes</legend>
            <div className="flex flex-wrap gap-x-3 gap-y-1">
              {(ext.requested_scopes.length ? ext.requested_scopes : ext.scopes).map((scope) => (
                <label key={scope} className="inline-flex items-start gap-1.5">
                  <input
                    type="checkbox"
                    className="mt-0.5 h-6 w-6 shrink-0"
                    aria-label={`New instance scope ${scope}`}
                    checked={instanceScopes.includes(scope)}
                    onChange={(e) =>
                      setInstanceScopes((prev) =>
                        e.target.checked
                          ? [...prev, scope]
                          : prev.filter((x) => x !== scope)
                      )
                    }
                  />
                  <span>{scopeLabel(scope)}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset className="text-[12px]">
            <legend className="mb-0.5 text-[var(--cv-ink-muted)]">
              PAN limit:{" "}
              <span className="text-[var(--cv-ink)] font-semibold">
                {instancePanIds.length === 0
                  ? "All PANs"
                  : `Only ${instancePanIds.length} ticked`}
              </span>
            </legend>
            <div className="flex flex-wrap gap-x-3 gap-y-1">
              {pans.map((p) => (
                <label key={p.pan_id} className="inline-flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    className="h-6 w-6 shrink-0"
                    aria-label={`New instance PAN ${p.label}`}
                    checked={instancePanIds.includes(p.pan_id)}
                    onChange={(e) =>
                      setInstancePanIds((prev) =>
                        e.target.checked
                          ? [...prev, p.pan_id]
                          : prev.filter((id) => id !== p.pan_id)
                      )
                    }
                  />
                  <span>
                    {maskPanText(p.label)} · {maskPanText(p.pan)}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={
                busy ||
                !instanceName.trim() ||
                (ext.requested_scopes.length > 0 && instanceScopes.length === 0)
              }
              onClick={() =>
                void run("Instance created.", async () => {
                  const created = await onAddInstance(ext.id, {
                    name: instanceName.trim(),
                    scopes: instanceScopes,
                    trust_level: instanceTrust,
                    expires_in_days: instanceExpiry || null,
                    pan_ids: instancePanIds.length > 0 ? instancePanIds : null,
                  });
                  setInstanceCreated(created);
                  setShowAddInstance(false);
                  setInstanceName("");
                })
              }
              className={btnPrimary}
            >
              Create instance
            </button>
            <button
              type="button"
              onClick={() => setShowAddInstance(false)}
              className={btnNeutral}
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {instanceCreated && (
        <TokenBox
          token={instanceCreated.token}
          expiresAt={instanceCreated.expires_at}
          label={`Copy the token for ${instanceCreated.extension.name}`}
          copyKey={`new-instance-${instanceCreated.extension.id}`}
          extensionId={instanceCreated.extension.id}
        />
      )}

      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] font-semibold text-[var(--cv-ink-muted)]">
          Granted scopes:
        </span>
        {ext.scopes.length === 0 && (
          <span className="text-[11.5px] text-[var(--cv-ink-muted)]">none</span>
        )}
        {ext.scopes.map((s) => (
          <span
            key={s}
            className="px-1.5 py-0.5 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] text-[11px]"
            title={s}
          >
            {scopeLabel(s)}
          </span>
        ))}
      </div>

      {ext.pending_scopes.length > 0 && !ext.revoked_at && (
        <div className="p-2.5 rounded-[2px] border border-[var(--cv-warning)]/60 bg-[var(--cv-warning-soft)] space-y-1.5 text-[12px]">
          <div className="font-semibold">
            This version requests new scope{ext.pending_scopes.length === 1 ? "" : "s"} — approve
            only what you expect:
          </div>
          <div className="flex flex-wrap gap-x-3 gap-y-1">
            {ext.pending_scopes.map((s) => (
              <label key={s} className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  className="h-6 w-6 shrink-0"
                  checked={pendingScopes.includes(s)}
                  onChange={(e) =>
                    setPendingScopes((prev) =>
                      e.target.checked ? [...prev, s] : prev.filter((x) => x !== s)
                    )
                  }
                />
                <span>{scopeLabel(s)}</span>
              </label>
            ))}
          </div>
          <button
            type="button"
            disabled={busy || pendingScopes.length === 0}
            onClick={() =>
              void run("Scopes approved.", async () => {
                const merged = Array.from(new Set([...ext.scopes, ...pendingScopes]));
                await onUpdate(ext.id, { scopes: merged });
              })
            }
            className={btnNeutral}
          >
            Approve selected scopes
          </button>
        </div>
      )}

      {!ext.revoked_at && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div className="space-y-2.5 order-2 lg:order-1">
            <div className="space-y-1.5">
              <label className="block text-[12px] font-semibold" htmlFor={`trust-${ext.id}`}>
                Trust level
              </label>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  id={`trust-${ext.id}`}
                  value={trust}
                  disabled={busy}
                  onChange={(e) => {
                    const next = e.target.value;
                    setTrust(next);
                    void run("Trust level updated.", () =>
                      onUpdate(ext.id, { trust_level: next })
                    );
                  }}
                  className={inputCls}
                >
                  {TRUST_LEVELS.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
                <span className="text-[11px] text-[var(--cv-ink-muted)]">
                  {TRUST_LEVELS.find((t) => t.value === trust)?.hint}
                </span>
              </div>
            </div>

            <div className="flex flex-wrap items-end gap-2 text-[12px]">
              <label className="block">
                <span className="block font-semibold mb-0.5">Expected at least every (hours)</span>
                <input
                  type="number"
                  min={1}
                  max={8760}
                  value={intervalDraft}
                  onChange={(e) => setIntervalDraft(e.target.value)}
                  placeholder="optional"
                  className={`${inputCls} w-[120px]`}
                />
              </label>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void run("Expected interval saved.", () =>
                    onUpdate(ext.id, {
                      expected_interval_hours: intervalDraft ? Number(intervalDraft) : null,
                      clear_expected_interval: !intervalDraft,
                    })
                  )
                }
                className={btnNeutral}
              >
                Save interval
              </button>
              {ext.quiet && (
                <span className="text-[11px] text-[var(--cv-warning)] font-semibold">
                  Quiet: it has not called for longer than expected.
                </span>
              )}
            </div>

            <ExtensionSettingsForm
              ext={ext}
              onSave={async (values) => {
                await onUpdate(ext.id, { settings_values: values });
              }}
            />

            <div className="space-y-1">
              <div className="text-[12px] font-semibold">Tokens</div>
              {ext.tokens.length === 0 ? (
                <div className="text-[11.5px] text-[var(--cv-ink-muted)]">No tokens.</div>
              ) : (
                <ul className="space-y-1">
                  {ext.tokens.map((t) => (
                    <li
                      key={t.id}
                      className="flex flex-wrap items-center justify-between gap-2 p-2 rounded-[2px] border border-[var(--cv-rule)] text-[11.5px]"
                    >
                      <span className="min-w-0 break-all">
                        <span className="font-mono-code">{t.token_prefix}…</span> ·{" "}
                        {t.allowed_pan_ids
                          ? `Only ${t.allowed_pan_ids
                              .map((pid) => {
                                const found = pans.find((p) => p.pan_id === pid);
                                return found ? maskPanText(found.label) : "a PAN";
                              })
                              .join(", ")}`
                          : "All PANs"}{" "}
                        ·{" "}
                        {t.revoked_at
                          ? "revoked"
                          : t.expires_at
                          ? `expires ${formatIstDate(t.expires_at)}`
                          : "no expiry"}{" "}
                        · {t.last_used_at ? `used ${formatIst(t.last_used_at)}` : "never used"}
                      </span>
                      {!t.revoked_at && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void run("Token revoked.", () => onRevokeToken(ext.id, t.id))
                          }
                          className="text-[11.5px] text-[var(--cv-loss)] font-semibold hover:underline"
                        >
                          Revoke token
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          <div className="space-y-2.5 order-1 lg:order-2">
            {ext.actions.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[12px] font-semibold">Actions</div>
                <div className="flex flex-wrap items-center gap-2">
                  {ext.actions.map((a: ExtensionActionDto) => {
                    const offlineBlocked = !ext.online && a.when_offline !== "queue";
                    return (
                      <button
                        key={a.id}
                        type="button"
                        disabled={busy || offlineBlocked}
                        title={
                          !ext.online
                            ? offlineBlocked
                              ? "Offline: this extension must be polling to accept this action."
                              : "Offline: the click will queue until it polls again."
                            : undefined
                        }
                        onClick={() =>
                          void run(
                            `Queued "${a.label}". The extension will pick it up when it polls.`,
                            () => onInvokeAction(ext.id, a.id)
                          )
                        }
                        className={btnPrimary}
                      >
                        <Play className="w-3.5 h-3.5" aria-hidden="true" />
                        <span>
                          {a.label}
                          {!ext.online
                            ? a.when_offline === "queue"
                              ? " (queue while offline)"
                              : " (offline)"
                            : ""}
                        </span>
                      </button>
                    );
                  })}
                </div>
                <div className="text-[11px] text-[var(--cv-ink-muted)]">
                  {ext.online
                    ? "Online: the extension is polling for clicks."
                    : ext.last_polled_at
                    ? `Offline · last seen ${formatIst(ext.last_polled_at)}`
                    : "Offline · never polled"}
                </div>
              </div>
            )}

            <InvocationList ext={ext} />

            <div className="space-y-1.5">
              <div className="text-[12px] font-semibold">Recent activity</div>
              {ext.recent_activity.length === 0 ? (
                <div className="text-[11.5px] text-[var(--cv-ink-muted)]">
                  Nothing submitted yet.
                </div>
              ) : (
                <ul className="space-y-1">
                  {ext.recent_activity.slice(0, 5).map((r) => (
                    <li key={r.receipt_id} className="text-[11.5px] break-words">
                      <span className="font-semibold">{r.kind}</span> · {r.status} ·{" "}
                      <span className="text-[var(--cv-ink-muted)]">{r.detail}</span> ·{" "}
                      <span className="font-mono-code">{formatIst(r.updated_at)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="space-y-1">
              <div className="text-[12px] font-semibold">
                Update manifest{" "}
                <span className="font-normal text-[var(--cv-ink-muted)]">
                  (applies to {instanceCount} instance{instanceCount === 1 ? "" : "s"} of type{" "}
                  {typeId})
                </span>
              </div>
              <input
                ref={manifestInputRef}
                type="file"
                accept=".toml,text/plain"
                aria-label="Choose updated manifest file"
                className="sr-only"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (!f) return;
                  void f.text().then((text) =>
                    run("Manifest updated. Any new scopes wait for your approval.", () =>
                      onUpdateManifest(ext.id, text)
                    )
                  );
                }}
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => manifestInputRef.current?.click()}
                className={btnNeutral}
              >
                <Upload className="w-3.5 h-3.5" aria-hidden="true" />
                Choose updated chavanni-extension.toml
              </button>
            </div>
          </div>
        </div>
      )}

      {(msg || err) && (
        <div
          role={err ? "alert" : "status"}
          className={`text-[12px] ${err ? "text-[var(--cv-error)]" : "text-[var(--cv-ink-muted)]"}`}
        >
          {err || msg}
        </div>
      )}
    </article>
  );
}

function AddExtensionForm({
  pans,
  onPreviewManifest,
  onCreate,
  onCreated,
}: {
  pans: PanDto[];
  onPreviewManifest: (toml: string) => Promise<ManifestPreviewResponse>;
  onCreate: (body: Record<string, unknown>) => Promise<ExtensionCreatedResponse>;
  onCreated: () => Promise<void> | void;
}) {
  const [mode, setMode] = useState<"manifest" | "script">("manifest");
  const [file, setFile] = useState<File | null>(null);
  const [manifestText, setManifestText] = useState("");
  const [preview, setPreview] = useState<ManifestPreviewResponse | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [name, setName] = useState("");
  const [label, setLabel] = useState("");
  const [scopes, setScopes] = useState<string[]>([]);
  const [scriptScopes, setScriptScopes] = useState<string[]>([]);
  const [trust, setTrust] = useState("review");
  const [expiry, setExpiry] = useState("90");
  const [panIds, setPanIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [created, setCreated] = useState<ExtensionCreatedResponse | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const autoNameRef = useRef("");

  const loadManifest = async (text: string) => {
    setManifestText(text);
    setPreview(null);
    setPreviewError(null);
    setCreated(null);
    if (!text.trim()) return;
    setPreviewBusy(true);
    try {
      const p = await onPreviewManifest(text);
      setPreview(p);
      setScopes(p.scopes);
      const nextAuto = p.id.replace(/[-_]/g, " ");
      setName((prev) => (!prev || prev === autoNameRef.current ? nextAuto : prev));
      autoNameRef.current = nextAuto;
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : "Could not read the manifest.");
    } finally {
      setPreviewBusy(false);
    }
  };

  const activeScopes = mode === "manifest" ? scopes : scriptScopes;
  const allScopes = mode === "manifest" ? preview?.scopes ?? [] : ALL_SCOPES;

  return (
    <section className="cv-card p-5 space-y-3.5">
      <div>
        <h2 className="text-[15px] font-semibold">Add an extension or script</h2>
        <p className="text-[12px] text-[var(--cv-ink-muted)] mt-0.5 leading-relaxed">
          You choose the scopes it may use. It writes only through Inbox → To review, and you can
          revoke its token here at any time.
        </p>
      </div>
      <div className="inline-flex items-center border border-[var(--cv-rule)] rounded-[2px] bg-[var(--cv-surface-raised)] p-1 text-[12px]">
        {(
          [
            ["manifest", "From chavanni-extension.toml"],
            ["script", "Script token without manifest"],
          ] as const
        ).map(([id, lbl]) => (
          <button
            key={id}
            type="button"
            onClick={() => {
              setMode(id);
              setCreated(null);
            }}
            className={`px-2.5 py-1 rounded-[2px] ${
              mode === id
                ? "bg-[var(--cv-accent)] text-[var(--cv-accent-ink)] font-semibold"
                : "text-[var(--cv-ink-muted)] hover:text-[var(--cv-ink)]"
            }`}
          >
            {lbl}
          </button>
        ))}
      </div>

      {mode === "manifest" && (
        <div className="space-y-2">
          <input
            ref={fileRef}
            type="file"
            accept=".toml,text/plain"
            aria-label="Choose manifest file"
            className="sr-only"
            onChange={(e) => {
              const f = e.target.files?.[0] || null;
              e.target.value = "";
              setFile(f);
              setCreated(null);
              if (f) void f.text().then(loadManifest);
            }}
          />
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={() => fileRef.current?.click()} className={btnNeutral}>
              <Upload className="w-3.5 h-3.5" aria-hidden="true" />
              Choose manifest file
            </button>
            <span className="text-[12px] text-[var(--cv-ink-muted)]">
              {file ? file.name : "or paste the manifest below"}
            </span>
          </div>
          <textarea
            aria-label="chavanni-extension.toml contents"
            rows={4}
            value={manifestText}
            onChange={(e) => {
              const text = e.target.value;
              setManifestText(text);
              setPreview(null);
              setPreviewError(null);
              setCreated(null);
            }}
            onBlur={() => {
              if (manifestText.trim() && !preview && !previewBusy) void loadManifest(manifestText);
            }}
            placeholder={[
              'id = "mail-fetcher"',
              'version = "0.1.0"',
              'contract = "chavanni/1"',
              "",
              "[scopes]",
              'submit = ["files"]',
            ].join("\n")}
            className={`${inputCls} w-full font-mono-code text-[11.5px]`}
          />
          {previewBusy && (
            <div className="text-[12px] text-[var(--cv-ink-muted)]">Reading manifest…</div>
          )}
          {previewError && (
            <div role="alert" className="text-[12px] text-[var(--cv-error)]">
              {previewError}
            </div>
          )}
          {preview && (
            <div className="p-2.5 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] text-[12px] space-y-1">
              <div>
                <span className="font-semibold">{preview.id}</span> v{preview.version} · contract{" "}
                <span className="font-mono-code">{preview.contract}</span>
              </div>
              {preview.actions.length > 0 && (
                <div className="text-[var(--cv-ink-muted)]">
                  Actions: {preview.actions.map((a) => a.label).join(", ")}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <label className="block text-[12.5px]">
          <span className="block font-semibold mb-0.5">Name</span>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={mode === "manifest" ? "From manifest" : "e.g. Laptop script"}
            className={`${inputCls} w-full`}
          />
        </label>
        <label className="block text-[12.5px]">
          <span className="block font-semibold mb-0.5">Token label (optional)</span>
          <input
            type="text"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder={name || "Same as name"}
            className={`${inputCls} w-full`}
          />
        </label>
      </div>

      {allScopes.length > 0 && (
        <fieldset className="text-[12px] space-y-1">
          <legend className="font-semibold mb-0.5">
            {mode === "manifest" ? "Approve requested scopes" : "Allowed scopes"}
          </legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1.5">
            {allScopes.map((s) => {
              const checked = activeScopes.includes(s);
              const toggle = () => {
                if (mode === "manifest") {
                  setScopes((prev) =>
                    prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]
                  );
                } else {
                  setScriptScopes((prev) =>
                    prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]
                  );
                }
              };
              return (
                <label key={s} className="inline-flex items-start gap-1.5">
                  <input
                    type="checkbox"
                    className="mt-0.5 h-6 w-6 shrink-0"
                    checked={checked}
                    onChange={toggle}
                  />
                  <span>
                    {scopeLabel(s)}
                    {mode === "manifest" && <span className="text-[var(--cv-ink-muted)]"> ({s})</span>}
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <label className="block text-[12.5px]">
          <span className="block font-semibold mb-0.5">Trust level</span>
          <select
            value={trust}
            onChange={(e) => setTrust(e.target.value)}
            className={`${inputCls} w-full`}
          >
            {TRUST_LEVELS.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          <span className="block text-[11px] text-[var(--cv-ink-muted)] mt-0.5">
            {TRUST_LEVELS.find((t) => t.value === trust)?.hint}
          </span>
        </label>
        <label className="block text-[12.5px]">
          <span className="block font-semibold mb-0.5">Token expires</span>
          <select
            value={expiry}
            onChange={(e) => setExpiry(e.target.value)}
            className={`${inputCls} w-full`}
          >
            <option value="30">in 30 days</option>
            <option value="90">in 90 days</option>
            <option value="365">in 1 year</option>
            <option value="">never</option>
          </select>
        </label>
      </div>

      <fieldset className="text-[12px]">
        <legend className="mb-1 text-[var(--cv-ink-muted)]">
          Which PANs may it see?{" "}
          {panIds.length === 0 ? (
            <span className="text-[var(--cv-ink)] font-semibold">All PANs</span>
          ) : (
            <span className="text-[var(--cv-ink)] font-semibold">
              Only the {panIds.length} ticked below
            </span>
          )}
        </legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {pans.map((p) => (
            <label key={p.pan_id} className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                className="h-6 w-6 shrink-0"
                checked={panIds.includes(p.pan_id)}
                onChange={(e) =>
                  setPanIds((prev) =>
                    e.target.checked ? [...prev, p.pan_id] : prev.filter((id) => id !== p.pan_id)
                  )
                }
              />
              <span>
                {maskPanText(p.label)} · {maskPanText(p.pan)}
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      {err && (
        <div role="alert" className="text-[12px] text-[var(--cv-error)]">
          {err}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={busy || (mode === "manifest" ? !preview || !manifestText.trim() : !name.trim() || scriptScopes.length === 0)}
          onClick={async () => {
            setBusy(true);
            setErr(null);
            try {
              const body: Record<string, unknown> = {
                name: name.trim() || preview?.id || "Extension",
                label: label.trim() || undefined,
                scopes: activeScopes,
                trust_level: trust,
                expires_in_days: expiry ? Number(expiry) : null,
                pan_ids: panIds.length > 0 ? panIds : null,
              };
              if (mode === "manifest") {
                body.manifest_toml = manifestText;
              }
              const res = await onCreate(body);
              setCreated(res);
              setFile(null);
              setManifestText("");
              setPreview(null);
              setPreviewError(null);
              setScopes([]);
              setScriptScopes([]);
              setName("");
              setLabel("");
              setPanIds([]);
              autoNameRef.current = "";
              await onCreated();
            } catch (e) {
              setErr(e instanceof Error ? e.message : "Could not add the extension.");
            } finally {
              setBusy(false);
            }
          }}
          className={btnPrimary}
        >
          <Plus className="w-3.5 h-3.5" aria-hidden="true" />
          {busy ? "Connecting…" : "Add and create token"}
        </button>
        <span className="text-[11.5px] text-[var(--cv-ink-muted)]">
          The token is shown once after you add the extension.
        </span>
      </div>

      {created && (
        <TokenBox
          token={created.token}
          expiresAt={created.expires_at}
          label={`Copy the token for ${created.extension.name} now`}
          copyKey="new-ext"
          extensionId={created.extension.id}
        />
      )}
    </section>
  );
}

export const SettingsConnectionsTab: React.FC<{
  sampleMode?: boolean;
  summary: SettingsSummaryResponse | null;
  extensions: ExtensionDto[];
  pendingCount: number;
  pans: PanDto[];
  httpConfigSnippet: string;
  stdioConfigSnippet: string;
  onUpdatePreferences: (
    prefs: Record<string, string>,
    confirmBackupSecondDir?: boolean
  ) => Promise<unknown>;
  onPreviewManifest: (toml: string) => Promise<ManifestPreviewResponse>;
  onCreateExtension: (body: Record<string, unknown>) => Promise<ExtensionCreatedResponse>;
  onAddExtensionInstance: (
    id: string,
    body: Record<string, unknown>
  ) => Promise<ExtensionCreatedResponse>;
  onUpdateExtension: (id: string, patch: Record<string, unknown>) => Promise<void>;
  onUpdateExtensionManifest: (id: string, toml: string) => Promise<void>;
  onResumeExtension: (id: string) => Promise<void>;
  onRevokeExtension: (id: string) => Promise<void>;
  onRevokeExtensionToken: (id: string, tokenId: number) => Promise<void>;
  onInvokeExtensionAction: (id: string, actionId: string) => Promise<void>;
  onRefresh: () => Promise<void> | void;
  setErrMsg: React.Dispatch<React.SetStateAction<string | null>>;
  setStatusMsg: React.Dispatch<React.SetStateAction<string | null>>;
}> = ({
  sampleMode = false,
  summary,
  extensions,
  pendingCount,
  pans,
  httpConfigSnippet,
  stdioConfigSnippet,
  onUpdatePreferences,
  onPreviewManifest,
  onCreateExtension,
  onAddExtensionInstance,
  onUpdateExtension,
  onUpdateExtensionManifest,
  onResumeExtension,
  onRevokeExtension,
  onRevokeExtensionToken,
  onInvokeExtensionAction,
  onRefresh,
  setErrMsg,
  setStatusMsg,
}) => {
  const openReview = useContext(OpenInboxReviewContext);
  const [showConfig, setShowConfig] = useState(false);
  const { copied, failed, copy } = useCopy();
  const activeCount = useMemo(
    () => extensions.filter((e) => !e.revoked_at).length,
    [extensions]
  );

  if (sampleMode) {
    return (
      <div role="note" className="cv-card p-5 space-y-2">
        <h2 className="text-[16px] font-semibold">Connections</h2>
        <p className="text-[12.5px] text-[var(--cv-ink-muted)] leading-relaxed">
          Extensions, action buttons and tokens apply to your real installation, so they are not
          editable while sample data is active. Switch back to your real data to add or manage
          connections.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="cv-card p-5 space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-[16px] font-semibold flex flex-wrap items-center gap-2">
              <span>Connections</span>
              <span className="px-2 py-0.5 text-[11px] rounded-[2px] border border-[var(--cv-gain)]/40 bg-[var(--cv-gain-soft)] text-[var(--cv-gain)]">
                Scoped tokens
              </span>
            </h2>
            <p className="text-[12px] text-[var(--cv-ink-muted)] mt-1 leading-relaxed">
              Everything that holds a token to Chavanni: AI assistants on{" "}
              <span className="font-mono-code text-[var(--cv-ink)]">
                {summary?.mcp_http_url || "/mcp"}
              </span>{" "}
              and extensions that deliver statements, propose changes or publish cards. Tokens
              only do what their scopes allow; every write waits in Inbox → To review.
            </p>
          </div>
          <ToggleSwitch
            checked={!!summary?.mcp_http_enabled}
            label={summary?.mcp_http_enabled ? "Network MCP enabled" : "Network MCP disabled"}
            ariaLabel="Toggle Network Streamable HTTP MCP"
            onChange={async (nextBool) => {
              setErrMsg(null);
              try {
                await onUpdatePreferences({ mcp_http_enabled: nextBool ? "true" : "false" });
                setStatusMsg(
                  nextBool
                    ? "Network Streamable HTTP MCP enabled."
                    : "Network Streamable HTTP MCP disabled."
                );
              } catch (err) {
                setErrMsg(err instanceof Error ? err.message : "Failed to update preference");
              }
            }}
          />
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <span className="text-[var(--cv-ink-muted)]">
            {activeCount} active connection{activeCount === 1 ? "" : "s"}.
          </span>
          {pendingCount > 0 && (
            <button
              type="button"
              onClick={() => openReview(null)}
              className="inline-flex items-center gap-1 text-[var(--cv-accent)] font-semibold hover:underline"
            >
              {pendingCount} item{pendingCount === 1 ? "" : "s"} waiting in Inbox → To review →
            </button>
          )}
          <button
            type="button"
            onClick={() => void onRefresh()}
            className="inline-flex items-center gap-1 text-[12px] text-[var(--cv-accent)] hover:underline"
          >
            <RefreshCw className="w-3 h-3" aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>

      {extensions.length === 0 ? (
        <div className="cv-card p-5 text-[12.5px] text-[var(--cv-ink-muted)] text-center">
          No connections yet. Add an extension from its manifest or create a token for a script
          below.
        </div>
      ) : (
        <div className="space-y-3">
          {extensions.map((ext) => (
            <ExtensionRow
              key={ext.id}
              ext={ext}
              pans={pans}
              instanceCount={
                extensions.filter((e) => (e.type_id || e.id) === (ext.type_id || ext.id)).length
              }
              onUpdate={onUpdateExtension}
              onUpdateManifest={onUpdateExtensionManifest}
              onResume={onResumeExtension}
              onRevoke={onRevokeExtension}
              onRevokeToken={onRevokeExtensionToken}
              onInvokeAction={onInvokeExtensionAction}
              onAddInstance={onAddExtensionInstance}
            />
          ))}
        </div>
      )}

      <AddExtensionForm
        pans={pans}
        onPreviewManifest={onPreviewManifest}
        onCreate={onCreateExtension}
        onCreated={onRefresh}
      />

      <div className="cv-card p-4 space-y-2">
        <button
          type="button"
          onClick={() => setShowConfig((v) => !v)}
          className="text-[13px] font-semibold text-[var(--cv-accent)] hover:underline"
        >
          {showConfig ? "Hide" : "Show"} MCP client configuration snippets
        </button>
        {showConfig && (
          <SettingsMcpConfig
            httpConfigSnippet={httpConfigSnippet}
            stdioConfigSnippet={stdioConfigSnippet}
            copiedKey={copied}
            copyFailedKey={failed}
            copyText={copy}
          />
        )}
      </div>
    </div>
  );
};
