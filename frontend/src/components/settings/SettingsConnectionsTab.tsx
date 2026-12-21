import {
  Check,
  Copy,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Trash2,
  Upload,
} from "lucide-react";
import React, { useContext, useEffect, useMemo, useRef, useState } from "react";
import type { components } from "../../api/schema";
import {
  ALL_SCOPES,
  OpenInboxReviewContext,
  TRUST_LEVELS,
  connectionKind,
  scopeLabel,
  trustLabel,
  type ConnectionKind,
  type ExtensionActionDto,
  type ExtensionCreatedResponse,
  type ExtensionDto,
  type ExtensionSettingProperty,
  type ExtensionSettingsSchema,
  type ManifestPreviewResponse,
  type ManifestUpdatePreviewResponse,
} from "../../lib/extensions";
import { formatIst, formatIstDate } from "../../lib/istDate";
import { maskPanText } from "../../lib/pan";
import { useCopy } from "../common/useCopy";
import { ToggleSwitch } from "../common/ToggleSwitch";
import { RightPanel } from "../shell/RightPanel";
import { SettingsMcpConfig } from "./SettingsMcpConfig";

type SettingsSummaryResponse = components["schemas"]["SettingsSummaryResponse"];
type PanDto = components["schemas"]["PanDto"];

const inputCls =
  "px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface)] text-[12.5px] text-[var(--cv-ink)] min-w-0";
const btnPrimary =
  "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[2px] bg-[var(--cv-accent)] hover:bg-[var(--cv-accent-hover)] text-[var(--cv-accent-ink)] text-[12.5px] font-semibold disabled:opacity-50";
const btnNeutral =
  "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface-raised)] text-[12.5px] font-semibold hover:border-[var(--cv-accent)] disabled:opacity-50";

function SettingField({
  extId,
  name,
  spec,
  value,
  onChange,
  disabled,
}: {
  extId: string;
  name: string;
  spec: ExtensionSettingProperty;
  value: unknown;
  onChange: (next: unknown) => void;
  disabled?: boolean;
}) {
  const id = `ext-setting-${extId}-${name}`;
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
          } else if (type === "list") {
            onChange(raw.split(",").map((s) => s.trim()).filter(Boolean));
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
            extId={ext.id}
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

function ScopePicker({
  label,
  scopes,
  selected,
  onChange,
  showTechnical = false,
}: {
  label: string;
  scopes: string[];
  selected: string[];
  onChange: React.Dispatch<React.SetStateAction<string[]>>;
  showTechnical?: boolean;
}) {
  if (scopes.length === 0) return null;
  return (
    <fieldset className="text-[12px] space-y-1">
      <legend className="font-semibold mb-0.5">{label}</legend>
      <div className="flex flex-wrap gap-x-4 gap-y-1.5">
        {scopes.map((scope) => (
          <label key={scope} className="inline-flex items-start gap-1.5">
            <input
              type="checkbox"
              className="mt-0.5 h-6 w-6 shrink-0"
              checked={selected.includes(scope)}
              onChange={(e) =>
                onChange((prev) =>
                  e.target.checked ? [...prev, scope] : prev.filter((x) => x !== scope)
                )
              }
            />
            <span>
              {scopeLabel(scope)}
              {showTechnical && (
                <span className="text-[var(--cv-ink-muted)]"> ({scope})</span>
              )}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function PanPicker({
  title,
  pans,
  selected,
  onChange,
}: {
  title: string;
  pans: PanDto[];
  selected: string[];
  onChange: React.Dispatch<React.SetStateAction<string[]>>;
}) {
  return (
    <fieldset className="text-[12px]">
      <legend className="mb-1 text-[var(--cv-ink-muted)]">
        {title}{" "}
        {selected.length === 0 ? (
          <span className="text-[var(--cv-ink)] font-semibold">All PANs</span>
        ) : (
          <span className="text-[var(--cv-ink)] font-semibold">
            Only the {selected.length} ticked below
          </span>
        )}
      </legend>
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {pans.map((p) => (
          <label key={p.pan_id} className="inline-flex items-center gap-1.5">
            <input
              type="checkbox"
              className="h-6 w-6 shrink-0"
              checked={selected.includes(p.pan_id)}
              onChange={(e) =>
                onChange((prev) =>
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
  );
}

function TrustExpiryFields({
  idPrefix,
  trust,
  setTrust,
  expiry,
  setExpiry,
  showTrust = true,
}: {
  idPrefix: string;
  trust: string;
  setTrust: (value: string) => void;
  expiry: string;
  setExpiry: (value: string) => void;
  showTrust?: boolean;
}) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
      {showTrust && (
        <label className="block text-[12.5px]" htmlFor={`${idPrefix}-trust`}>
          <span className="block font-semibold mb-0.5">Trust level</span>
          <select
            id={`${idPrefix}-trust`}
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
      )}
      <label className="block text-[12.5px]" htmlFor={`${idPrefix}-expiry`}>
        <span className="block font-semibold mb-0.5">Token expires</span>
        <select
          id={`${idPrefix}-expiry`}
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
  );
}

function TokenReveal({
  created,
  kind,
  httpConfigSnippet,
  stdioConfigSnippet,
  onDone,
  onAddAnother,
  onCopied,
}: {
  created: ExtensionCreatedResponse;
  kind: ConnectionKind | "instance";
  httpConfigSnippet: string;
  stdioConfigSnippet: string;
  onDone: () => void;
  onAddAnother: () => void;
  onCopied: () => void;
}) {
  const { copied, failed, copy } = useCopy();
  const setupText = `export CHAVANNI_URL="${typeof window !== "undefined" ? window.location.origin : "http://localhost:8765"}"\nexport CHAVANNI_EXTENSION_ID="${created.extension.id}"\nexport CHAVANNI_TOKEN="${created.token}"`;
  const httpWithToken = httpConfigSnippet.replace("<PASTE_CHV_TOKEN>", created.token);
  const copyAndMark = async (key: string, text: string) => {
    if (await copy(key, text)) onCopied();
  };
  const assistant = kind === "assistant";
  const runnerSetup = kind === "extension" || kind === "instance";
  const isScript = kind === "script";
  const heading = assistant
    ? `Assistant token for ${created.extension.name}`
    : kind === "extension"
    ? `${created.extension.name} connected`
    : kind === "instance"
    ? `Instance for ${created.extension.name} created`
    : `Script token for ${created.extension.name}`;
  return (
    <div className="space-y-3">
      <div>
        <h3 className="text-[15px] font-semibold">{heading}</h3>
        <p className="text-[12px] text-[var(--cv-ink-muted)] mt-0.5">
          This token is shown once. Copy it now
          {created.expires_at ? `; it expires ${formatIstDate(created.expires_at)}.` : "; it does not expire."}
        </p>
      </div>
      <div className="p-3 rounded-[2px] border border-[var(--cv-gain)] bg-[var(--cv-gain-soft)] space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-[12px] font-semibold text-[var(--cv-gain)]">
            Extension token
          </span>
          <button
            type="button"
            onClick={() => void copyAndMark("reveal-token", created.token)}
            className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-[2px] border border-[var(--cv-gain)] bg-[var(--cv-surface-raised)] text-[11.5px]"
          >
            {copied === "reveal-token" ? (
              <Check className="w-3 h-3 text-[var(--cv-gain)]" aria-hidden="true" />
            ) : (
              <Copy className="w-3 h-3" aria-hidden="true" />
            )}
            <span>{copied === "reveal-token" ? "Copied token" : "Copy token"}</span>
          </button>
        </div>
        {failed === "reveal-token" && (
          <p role="status" className="text-[11px] text-[var(--cv-warning)]">
            Couldn&apos;t copy automatically — select the token text and copy it by hand.
          </p>
        )}
        <div className="font-mono-code text-[12.5px] p-2.5 rounded-[2px] bg-[var(--cv-surface-raised)] border border-[var(--cv-rule)] select-all break-all">
          {created.token}
        </div>
      </div>

      {runnerSetup && (
        <div className="p-3 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[12px] font-semibold">Runner setup</span>
            <button
              type="button"
              onClick={() => void copyAndMark("reveal-runner", setupText)}
              className={btnNeutral}
            >
              {copied === "reveal-runner" ? (
                <Check className="w-3 h-3 text-[var(--cv-gain)]" aria-hidden="true" />
              ) : (
                <Copy className="w-3 h-3" aria-hidden="true" />
              )}
              <span>{copied === "reveal-runner" ? "Copied runner setup" : "Copy runner setup"}</span>
            </button>
          </div>
          <p className="text-[11.5px] text-[var(--cv-ink-muted)]">
            Paste this whole block into the runner&apos;s <strong>Add extension</strong> step 2.2.
          </p>
          {failed === "reveal-runner" && (
            <p role="status" className="text-[11px] text-[var(--cv-warning)]">
              Couldn&apos;t copy automatically — select the runner setup and copy it by hand.
            </p>
          )}
          <pre className="font-mono-code text-[11px] p-2 rounded-[2px] bg-[var(--cv-surface-raised)] border border-[var(--cv-rule)] overflow-x-auto select-all">
            {setupText}
          </pre>
        </div>
      )}

      {assistant && (
        <div className="p-3 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[12px] font-semibold">Remote client (HTTP)</span>
            <button
              type="button"
              onClick={() => void copyAndMark("reveal-http", httpWithToken)}
              className={btnNeutral}
            >
              {copied === "reveal-http" ? (
                <Check className="w-3 h-3 text-[var(--cv-gain)]" aria-hidden="true" />
              ) : (
                <Copy className="w-3 h-3" aria-hidden="true" />
              )}
              <span>{copied === "reveal-http" ? "Copied HTTP config" : "Copy HTTP config"}</span>
            </button>
          </div>
          <p className="text-[11.5px] text-[var(--cv-ink-muted)]">
            Paste into your MCP client. Local (stdio) setup runs on this machine and needs no token.
          </p>
          {failed === "reveal-http" && (
            <p role="status" className="text-[11px] text-[var(--cv-warning)]">
              Couldn&apos;t copy automatically — select the config and copy it by hand.
            </p>
          )}
          <pre className="font-mono-code text-[11px] p-2 rounded-[2px] bg-[var(--cv-surface-raised)] border border-[var(--cv-rule)] overflow-x-auto select-all">
            {httpWithToken}
          </pre>
          <details>
            <summary className="text-[11.5px] font-semibold">Local (stdio) config — no token needed</summary>
            <pre className="font-mono-code text-[11px] p-2 mt-1 rounded-[2px] bg-[var(--cv-surface-raised)] border border-[var(--cv-rule)] overflow-x-auto select-all">
              {stdioConfigSnippet}
            </pre>
          </details>
        </div>
      )}

      {isScript && (
        <div className="p-3 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] text-[12px] text-[var(--cv-ink-muted)]">
          Use this token as <code className="font-mono-code">Authorization: Bearer &lt;token&gt;</code> from your script. It can only use the scopes you selected.
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 pt-1">
        <button type="button" className={btnPrimary} onClick={onDone}>
          Done
        </button>
        <button type="button" className={btnNeutral} onClick={onAddAnother}>
          Add another
        </button>
      </div>
    </div>
  );
}

type AddMode = "choose" | "manifest" | "assistant" | "script" | "instance";

function AddConnectionPanel({
  mode: initialMode,
  sourceExt,
  pans,
  httpConfigSnippet,
  stdioConfigSnippet,
  onPreviewManifest,
  onCreate,
  onAddInstance,
  onClose,
  onDone,
}: {
  mode: AddMode;
  sourceExt?: ExtensionDto;
  pans: PanDto[];
  httpConfigSnippet: string;
  stdioConfigSnippet: string;
  onPreviewManifest: (toml: string) => Promise<ManifestPreviewResponse>;
  onCreate: (body: Record<string, unknown>) => Promise<ExtensionCreatedResponse>;
  onAddInstance: (id: string, body: Record<string, unknown>) => Promise<ExtensionCreatedResponse>;
  onClose: () => void;
  onDone: (createdId?: string) => void;
}) {
  const [mode, setMode] = useState<AddMode>(initialMode);
  const [file, setFile] = useState<File | null>(null);
  const [manifestText, setManifestText] = useState("");
  const [preview, setPreview] = useState<ManifestPreviewResponse | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [name, setName] = useState(initialMode === "assistant" ? "AI assistant" : "");
  const [label, setLabel] = useState("");
  const [selectedScopes, setSelectedScopes] = useState<string[]>(() =>
    initialMode === "assistant"
      ? ALL_SCOPES.filter((s) => s.startsWith("read:"))
      : initialMode === "instance" && sourceExt
      ? [...(sourceExt.requested_scopes.length ? sourceExt.requested_scopes : sourceExt.scopes)]
      : []
  );
  const [trust, setTrust] = useState("review");
  const [expiry, setExpiry] = useState("90");
  const [panIds, setPanIds] = useState<string[]>([]);
  const [showWriteScopes, setShowWriteScopes] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [created, setCreated] = useState<ExtensionCreatedResponse | null>(null);
  const [createdKind, setCreatedKind] = useState<ConnectionKind | "instance">("extension");
  const [copiedOnce, setCopiedOnce] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const autoNameRef = useRef("");
  const readScopes = useMemo(() => ALL_SCOPES.filter((s) => s.startsWith("read:")), []);
  const writeScopes = useMemo(() => ALL_SCOPES.filter((s) => !s.startsWith("read:")), []);
  const loadManifest = async (text: string) => {
    setManifestText(text);
    setPreview(null);
    setPreviewError(null);
    if (!text.trim()) return;
    setPreviewBusy(true);
    try {
      const p = await onPreviewManifest(text);
      setPreview(p);
      setSelectedScopes(p.scopes);
      const nextAuto = p.id.replace(/[-_]/g, " ");
      setName((prev) => (!prev || prev === autoNameRef.current ? nextAuto : prev));
      autoNameRef.current = nextAuto;
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : "Could not read the manifest.");
    } finally {
      setPreviewBusy(false);
    }
  };

  const chooseMode = (next: "manifest" | "assistant" | "script") => {
    setMode(next);
    setErr(null);
    setPreviewError(null);
    setCreated(null);
    setCopiedOnce(false);
    if (next === "assistant") {
      setSelectedScopes([...readScopes]);
      setName((prev) => prev || "AI assistant");
      setTrust("review");
    } else if (next === "script") {
      setSelectedScopes([]);
      setName("");
    } else if (next === "manifest") {
      setSelectedScopes([]);
    }
  };

  const resetForAnother = () => {
    setCreated(null);
    setCopiedOnce(false);
    setErr(null);
    setFile(null);
    setManifestText("");
    setPreview(null);
    setPreviewError(null);
    setLabel("");
    setPanIds([]);
    setShowWriteScopes(false);
    autoNameRef.current = "";
    if (initialMode === "instance" && sourceExt) {
      setMode("instance");
      setName("");
      setTrust("review");
      setExpiry("90");
      setSelectedScopes([...(sourceExt.requested_scopes.length ? sourceExt.requested_scopes : sourceExt.scopes)]);
    } else if (initialMode === "choose") {
      setMode("choose");
      setName("");
      setSelectedScopes([]);
      setTrust("review");
      setExpiry("90");
    } else {
      setMode(initialMode);
      setName(initialMode === "assistant" ? "AI assistant" : "");
      setSelectedScopes(initialMode === "assistant" ? [...readScopes] : []);
      setTrust("review");
      setExpiry("90");
    }
  };

  const requestClose = () => {
    if (created && !copiedOnce) {
      if (!window.confirm("You haven't copied this token. Close anyway?")) return;
    }
    onClose();
  };

  const submitLabel =
    mode === "manifest"
      ? "Connect extension"
      : mode === "assistant"
      ? "Create assistant token"
      : mode === "script"
      ? "Create script token"
      : "Create instance";

  const title = created
    ? "Connection created"
    : mode === "choose"
    ? "Add connection"
    : mode === "instance" && sourceExt
    ? `New instance of ${sourceExt.name}`
    : mode === "manifest"
    ? "Connect extension from manifest"
    : mode === "assistant"
    ? "Create assistant token"
    : "Create script token";

  const canSubmit = (() => {
    if (busy) return false;
    if (mode === "manifest") return Boolean(manifestText.trim() && preview);
    if (mode === "assistant" || mode === "script" || mode === "instance") return Boolean(name.trim() && selectedScopes.length > 0);
    return false;
  })();

  const submit = async () => {
    if (!canSubmit) return;
    setBusy(true);
    setErr(null);
    try {
      let res: ExtensionCreatedResponse;
      if (mode === "instance" && sourceExt) {
        res = await onAddInstance(sourceExt.id, {
          name: name.trim(),
          scopes: selectedScopes,
          trust_level: trust,
          expires_in_days: expiry ? Number(expiry) : null,
          pan_ids: panIds.length > 0 ? panIds : null,
        });
        setCreatedKind("instance");
      } else if (mode === "manifest") {
        res = await onCreate({
          name: name.trim() || preview?.id || "Extension",
          label: label.trim() || undefined,
          scopes: selectedScopes,
          trust_level: trust,
          expires_in_days: expiry ? Number(expiry) : null,
          pan_ids: panIds.length > 0 ? panIds : null,
          manifest_toml: manifestText,
        });
        setCreatedKind("extension");
      } else if (mode === "assistant" || mode === "script") {
        res = await onCreate({
          name: name.trim(),
          label: label.trim() || undefined,
          scopes: selectedScopes,
          trust_level: mode === "assistant" ? "review" : trust,
          expires_in_days: expiry ? Number(expiry) : null,
          pan_ids: panIds.length > 0 ? panIds : null,
        });
        setCreatedKind(mode === "assistant" ? "assistant" : "script");
      } else {
        return;
      }
      setCreated(res);
      setCopiedOnce(false);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not add the connection.");
    } finally {
      setBusy(false);
    }
  };

  const visibleScopes =
    mode === "manifest"
      ? preview?.scopes ?? []
      : mode === "assistant"
      ? readScopes
      : mode === "instance" && sourceExt
      ? sourceExt.requested_scopes.length
        ? sourceExt.requested_scopes
        : sourceExt.scopes
      : ALL_SCOPES;
  const showAdvanced = mode === "assistant" && showWriteScopes;

  return (
    <RightPanel open title={title} onClose={requestClose}>
      {created ? (
        <TokenReveal
          created={created}
          kind={createdKind}
          httpConfigSnippet={httpConfigSnippet}
          stdioConfigSnippet={stdioConfigSnippet}
          onCopied={() => setCopiedOnce(true)}
          onDone={() => {
            if (created && !copiedOnce && !window.confirm("You haven't copied this token. Close anyway?")) return;
            onDone(created.extension.id);
          }}
          onAddAnother={resetForAnother}
        />
      ) : mode === "choose" ? (
        <div className="space-y-3">
          <p className="text-[12.5px] text-[var(--cv-ink-muted)] leading-relaxed">
            Choose what you are connecting. You can change or revoke it later.
          </p>
          <div className="space-y-2">
            <button
              type="button"
              onClick={() => chooseMode("manifest")}
              className="w-full text-left cv-card p-3.5 hover:border-[var(--cv-accent)]"
            >
              <div className="text-[13px] font-semibold">Extension from manifest</div>
              <div className="text-[12px] text-[var(--cv-ink-muted)] mt-0.5">
                Paste or upload a <span className="font-mono-code">chavanni-extension.toml</span>. Approve the scopes it requests.
              </div>
            </button>
            <button
              type="button"
              onClick={() => chooseMode("assistant")}
              className="w-full text-left cv-card p-3.5 hover:border-[var(--cv-accent)]"
            >
              <div className="text-[13px] font-semibold">AI assistant (MCP)</div>
              <div className="text-[12px] text-[var(--cv-ink-muted)] mt-0.5">
                Read-only token for Claude, ChatGPT or another MCP client. Pre-selects the read scopes.
              </div>
            </button>
            <button
              type="button"
              onClick={() => chooseMode("script")}
              className="w-full text-left cv-card p-3.5 hover:border-[var(--cv-accent)]"
            >
              <div className="text-[13px] font-semibold">Script token</div>
              <div className="text-[12px] text-[var(--cv-ink-muted)] mt-0.5">
                Choose the scopes yourself for a script or automation.
              </div>
            </button>
          </div>
          <div className="flex justify-end">
            <button type="button" className={btnNeutral} onClick={requestClose}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {mode !== "instance" && (
            <button type="button" className="text-[12px] text-[var(--cv-accent)] hover:underline" onClick={() => { setMode("choose"); setErr(null); }}>
              ← Back to connection types
            </button>
          )}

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
                rows={5}
                value={manifestText}
                onChange={(e) => {
                  const text = e.target.value;
                  setManifestText(text);
                  setPreview(null);
                  setPreviewError(null);
                }}
                onBlur={() => {
                  if (manifestText.trim() && !preview && !previewBusy) void loadManifest(manifestText);
                }}
                placeholder={'id = "mail-fetcher"\nversion = "0.1.0"\ncontract = "chavanni/1"\n\n[scopes]\nsubmit = ["files"]'}
                className={`${inputCls} w-full font-mono-code text-[11.5px]`}
              />
              {previewBusy && <div className="text-[12px] text-[var(--cv-ink-muted)]">Reading manifest…</div>}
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
                placeholder={
                  mode === "manifest" ? "From manifest" : mode === "assistant" ? "e.g. Claude Desktop" : "e.g. Laptop script or Work Gmail"
                }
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

          {(mode === "manifest" || mode === "instance" || mode === "script") && (
            <ScopePicker
              label={
                mode === "manifest"
                  ? "Approve requested scopes"
                  : mode === "instance"
                  ? "Approved scopes for this instance"
                  : "Allowed scopes"
              }
              scopes={visibleScopes}
              selected={selectedScopes}
              onChange={setSelectedScopes}
              showTechnical={mode === "manifest"}
            />
          )}

          {mode === "assistant" && (
            <div className="space-y-2">
              <ScopePicker
                label="Allowed read scopes"
                scopes={readScopes}
                selected={selectedScopes}
                onChange={setSelectedScopes}
              />
              <button
                type="button"
                onClick={() => setShowWriteScopes((v) => !v)}
                className="text-[12px] text-[var(--cv-accent)] hover:underline"
              >
                {showWriteScopes ? "Hide write scopes" : "Advanced: allow write scopes"}
              </button>
              {showAdvanced && (
                <ScopePicker
                  label="Write scopes (require review unless auto-apply)"
                  scopes={writeScopes}
                  selected={selectedScopes}
                  onChange={setSelectedScopes}
                />
              )}
            </div>
          )}

          <PanPicker
            title={mode === "instance" ? "PAN limit for this instance:" : "Which PANs may it see?"}
            pans={pans}
            selected={panIds}
            onChange={setPanIds}
          />

          <TrustExpiryFields
            idPrefix={`add-${mode}`}
            trust={trust}
            setTrust={setTrust}
            expiry={expiry}
            setExpiry={setExpiry}
            showTrust={mode !== "assistant"}
          />

          {mode === "instance" && (
            <p className="text-[11.5px] text-[var(--cv-ink-muted)]">
              A new instance gets its own token, scopes, PAN limit and settings. Existing instances are unchanged.
            </p>
          )}

          {err && (
            <div role="alert" className="text-[12px] text-[var(--cv-error)]">
              {err}
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <button type="button" disabled={!canSubmit} onClick={() => void submit()} className={btnPrimary}>
              <Plus className="w-3.5 h-3.5" aria-hidden="true" />
              {busy ? "Creating…" : submitLabel}
            </button>
            <button type="button" className={btnNeutral} onClick={requestClose}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </RightPanel>
  );
}

function ManifestDiffGroup({
  label,
  added = [],
  removed = [],
  extra = [],
}: {
  label: string;
  added?: string[];
  removed?: string[];
  extra?: string[];
}) {
  if (added.length === 0 && removed.length === 0 && extra.length === 0) return null;
  return (
    <>
      {added.map((value) => (
        <li key={`add-${label}-${value}`} className="text-[var(--cv-gain)]">
          + {label}: {value}
        </li>
      ))}
      {removed.map((value) => (
        <li key={`remove-${label}-${value}`} className="text-[var(--cv-loss)]">
          - {label}: {value}
        </li>
      ))}
      {extra.map((value) => (
        <li key={`extra-${label}-${value}`}>{label}: {value}</li>
      ))}
    </>
  );
}

function ManifestUpdateControl({
  ext,
  onPreview,
  onUpdate,
}: {
  ext: ExtensionDto;
  onPreview: (id: string, toml: string) => Promise<ManifestUpdatePreviewResponse>;
  onUpdate: (
    id: string,
    toml: string,
    expectedManifestSha256?: string
  ) => Promise<void>;
}) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [preview, setPreview] = useState<ManifestUpdatePreviewResponse | null>(null);
  const [sourceToml, setSourceToml] = useState("");
  const [status, setStatus] = useState<string | null>(null);

  const closePanel = () => {
    if (busy) return;
    setPanelOpen(false);
    setErr(null);
    setPreview(null);
    setSourceToml("");
  };
  const diff = preview?.diff;

  return (
    <>
      <input
        ref={fileRef}
        type="file"
        accept=".toml,text/plain"
        aria-label={`Choose updated manifest file for ${ext.name}`}
        className="sr-only"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (!f) return;
          setStatus(null);
          setErr(null);
          setPreview(null);
          setSourceToml("");
          setPanelOpen(true);
          setBusy(true);
          void f
            .text()
            .then(async (toml) => {
              setSourceToml(toml);
              const next = await onPreview(ext.id, toml);
              setPreview(next);
            })
            .catch((e2) => setErr(e2 instanceof Error ? e2.message : "Could not preview manifest."))
            .finally(() => setBusy(false));
        }}
      />
      <button
        type="button"
        disabled={busy}
        onClick={() => fileRef.current?.click()}
        className={btnNeutral}
      >
        <Upload className="w-3.5 h-3.5" aria-hidden="true" />
        Update manifest
      </button>
      {status && (
        <span role="status" className="text-[11.5px] text-[var(--cv-ink-muted)]">
          {status}
        </span>
      )}
      <RightPanel
        open={panelOpen}
        title={`Update manifest · ${ext.name}`}
        subtitle={ext.type_id || ext.id}
        onClose={closePanel}
      >
        <div className="space-y-4">
          {busy && !preview && (
            <p className="text-[12.5px] text-[var(--cv-ink-muted)]">Reading and checking manifest…</p>
          )}
          {err && (
            <div role="alert" className="text-[12px] text-[var(--cv-error)]">
              {err}
            </div>
          )}
          {preview && diff && (
            <>
              <div>
                <div className="text-[13px] font-semibold">
                  v{preview.current_version} → v{preview.version}
                </div>
                <div className="text-[11.5px] text-[var(--cv-ink-muted)] mt-0.5">
                  Contract <span className="font-mono-code">{preview.contract}</span>
                  {preview.requires.length > 0 && (
                    <> · requires {preview.requires.join(", ")}</>
                  )}
                </div>
              </div>
              {preview.changed ? (
                <div>
                  <div className="text-[12px] font-semibold mb-1">Changes for every instance of this type</div>
                  <ul className="space-y-1 text-[12px] font-mono-code break-words p-2.5 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)]">
                    {diff.contract && (
                      <li>
                        contract: {diff.contract.from} → {diff.contract.to}
                      </li>
                    )}
                    <ManifestDiffGroup label="requires" {...diff.requires} />
                    <ManifestDiffGroup label="scopes" {...diff.scopes} />
                    <ManifestDiffGroup
                      label="settings"
                      added={diff.settings.added}
                      removed={diff.settings.removed}
                      extra={[
                        ...diff.settings.type_changed.map((v) => `type changed: ${v}`),
                        ...diff.settings.changed.map((v) => `changed: ${v}`),
                        ...diff.settings.required_added.map((v) => `required added: ${v}`),
                        ...diff.settings.required_removed.map((v) => `required removed: ${v}`),
                      ]}
                    />
                    <ManifestDiffGroup
                      label="actions"
                      added={diff.actions.added}
                      removed={diff.actions.removed}
                      extra={diff.actions.changed.map((v) => `changed: ${v}`)}
                    />
                    <ManifestDiffGroup label="limits changed" added={diff.limits.changed} />
                    {diff.other_changed.length > 0 && (
                      <li>other fields changed: {diff.other_changed.join(", ")}</li>
                    )}
                  </ul>
                </div>
              ) : (
                <p className="text-[12.5px] text-[var(--cv-ink-muted)]">
                  No schema changes in this manifest.
                </p>
              )}
              {preview.warnings.map((warning) => (
                <div
                  key={warning}
                  role="note"
                  className="p-2.5 rounded-[2px] border border-[var(--cv-warning)]/60 bg-[var(--cv-warning-soft)] text-[12px] text-[var(--cv-warning)]"
                >
                  {warning}
                </div>
              ))}
              <p className="text-[11.5px] text-[var(--cv-ink-muted)]">
                New scopes wait for your approval on each instance. Existing scopes, names and settings stay with each instance.
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={busy}
                  className={btnPrimary}
                  onClick={() => {
                    setBusy(true);
                    setErr(null);
                    void onUpdate(ext.id, sourceToml, preview.current_manifest_sha256)
                      .then(() => {
                        setPanelOpen(false);
                        setPreview(null);
                        setSourceToml("");
                        setStatus("Manifest updated.");
                      })
                      .catch((e) => setErr(e instanceof Error ? e.message : "Could not update manifest."))
                      .finally(() => setBusy(false));
                  }}
                >
                  Apply manifest update
                </button>
                <button type="button" disabled={busy} className={btnNeutral} onClick={closePanel}>
                  Cancel
                </button>
              </div>
            </>
          )}
          {!busy && !preview && !err && (
            <p className="text-[12.5px] text-[var(--cv-ink-muted)]">Choose a manifest file to preview changes.</p>
          )}
          {!preview && (
            <div className="flex justify-end">
              <button type="button" disabled={busy} className={btnNeutral} onClick={closePanel}>
                Close
              </button>
            </div>
          )}
        </div>
      </RightPanel>
    </>
  );
}

function ExtensionRow({
  ext,
  pans,
  expanded,
  onToggle,
  onOpenAddInstance,
  onUpdate,
  onPreviewManifestUpdate,
  onUpdateManifest,
  onResume,
  onRevoke,
  onRevokeToken,
  onInvokeAction,
  hideTypeActions,
}: {
  ext: ExtensionDto;
  pans: PanDto[];
  expanded: boolean;
  onToggle: () => void;
  onOpenAddInstance: () => void;
  onUpdate: (id: string, patch: Record<string, unknown>) => Promise<void>;
  onPreviewManifestUpdate: (
    id: string,
    toml: string
  ) => Promise<ManifestUpdatePreviewResponse>;
  onUpdateManifest: (
    id: string,
    toml: string,
    expectedManifestSha256?: string
  ) => Promise<void>;
  onResume: (id: string) => Promise<void>;
  onRevoke: (id: string) => Promise<void>;
  onRevokeToken: (id: string, tokenId: number) => Promise<void>;
  onInvokeAction: (id: string, actionId: string) => Promise<void>;
  hideTypeActions: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [confirmRevoke, setConfirmRevoke] = useState(false);
  const [pendingScopes, setPendingScopes] = useState<string[]>(ext.pending_scopes || []);
  const [trust, setTrust] = useState(ext.trust_level);
  const [intervalDraft, setIntervalDraft] = useState(
    ext.expected_interval_hours == null ? "" : String(ext.expected_interval_hours)
  );
  const activeTokens = ext.tokens.filter((t) => !t.revoked_at);
  const paused = !!ext.paused_at || activeTokens.some((t) => !!t.paused_at);
  const bodyId = `connection-body-${ext.id}`;
  const kind = connectionKind(ext);

  useEffect(() => {
    setPendingScopes(ext.pending_scopes || []);
  }, [ext.id, ext.pending_scopes]);
  useEffect(() => {
    setTrust(ext.trust_level);
  }, [ext.id, ext.trust_level]);
  useEffect(() => {
    setIntervalDraft(ext.expected_interval_hours == null ? "" : String(ext.expected_interval_hours));
  }, [ext.id, ext.expected_interval_hours]);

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

  const status = paused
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

  const firstAction = ext.actions[0];
  const offlineBlocked = firstAction && !ext.online && firstAction.when_offline !== "queue";

  return (
    <article id={`connection-${ext.id}`} data-connection-id={ext.id} className="cv-card p-4 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <h3 className="text-[14px] font-semibold break-words">{ext.name}</h3>
            <span className="font-mono-code text-[11px] text-[var(--cv-ink-muted)]">
              {ext.id} · v{ext.version}
            </span>
          </div>
          <div className="text-[11.5px] text-[var(--cv-ink-muted)] flex flex-wrap items-center gap-x-2 gap-y-0.5">
            <span
              className={`px-1.5 py-0.5 rounded-[2px] border font-semibold ${
                paused || ext.quiet
                  ? "border-[var(--cv-warning)]/50 bg-[var(--cv-warning-soft)] text-[var(--cv-warning)]"
                  : ext.online && ext.actions.length > 0
                  ? "border-[var(--cv-gain)]/40 bg-[var(--cv-gain-soft)] text-[var(--cv-gain)]"
                  : "border-[var(--cv-rule)] bg-[var(--cv-surface-sunken)] text-[var(--cv-ink-muted)]"
              }`}
            >
              {status}
            </span>
            {ext.last_seen_at && <span>Last seen {formatIst(ext.last_seen_at)}</span>}
            <span>{ext.scopes.length} scope{ext.scopes.length === 1 ? "" : "s"}</span>
            <span>{trustLabel(ext.trust_level)}</span>
            {kind === "script" && <span>Script</span>}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {paused && (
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
          {!paused && firstAction && (
            <button
              type="button"
              disabled={busy || Boolean(offlineBlocked)}
              title={
                !ext.online
                  ? offlineBlocked
                    ? "Offline: this extension must be polling to accept this action."
                    : "Offline: the click will queue until it polls again."
                  : undefined
              }
              onClick={() =>
                void run(
                  `Queued "${firstAction.label}". The extension will pick it up when it polls.`,
                  () => onInvokeAction(ext.id, firstAction.id)
                )
              }
              className={btnPrimary}
            >
              <Play className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{firstAction.label}</span>
            </button>
          )}
          <button
            type="button"
            aria-expanded={expanded}
            aria-controls={bodyId}
            onClick={onToggle}
            className={btnNeutral}
          >
            {expanded ? "Close" : "Manage"}
          </button>
        </div>
      </div>

      {paused && (
        <div className="p-2.5 rounded-[2px] border border-[var(--cv-warning)]/60 bg-[var(--cv-warning-soft)] text-[12px]">
          Your tokens paused after a restore. Check the scopes below, then press <strong>Resume</strong> to let this extension talk to Chavanni again.
        </div>
      )}

      {ext.pending_scopes.length > 0 && (
        <div className="p-2.5 rounded-[2px] border border-[var(--cv-warning)]/60 bg-[var(--cv-warning-soft)] space-y-1.5 text-[12px]">
          <div className="font-semibold">
            This version requests new scope{ext.pending_scopes.length === 1 ? "" : "s"} — approve only what you expect:
          </div>
          <div className="flex flex-wrap gap-x-3 gap-y-1">
            {ext.pending_scopes.map((scope) => (
              <label key={scope} className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  className="h-6 w-6 shrink-0"
                  checked={pendingScopes.includes(scope)}
                  onChange={(e) =>
                    setPendingScopes((prev) =>
                      e.target.checked ? [...prev, scope] : prev.filter((x) => x !== scope)
                    )
                  }
                />
                <span>{scopeLabel(scope)}</span>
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

      {expanded && (
        <div id={bodyId} className="space-y-4 border-t border-[var(--cv-rule)] pt-3">
          <div className="space-y-2">
            <div className="text-[12px] font-semibold">Actions &amp; activity</div>
            {ext.actions.length > 0 ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  {ext.actions.map((a: ExtensionActionDto) => {
                    const blocked = !ext.online && a.when_offline !== "queue";
                    return (
                      <button
                        key={a.id}
                        type="button"
                        disabled={busy || blocked}
                        title={
                          !ext.online
                            ? blocked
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
                        className={btnNeutral}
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
              </>
            ) : (
              <div className="text-[11.5px] text-[var(--cv-ink-muted)]">No actions declared.</div>
            )}
            <InvocationList ext={ext} />
            <div className="space-y-1.5">
              <div className="text-[12px] font-semibold">Recent activity</div>
              {ext.recent_activity.length === 0 ? (
                <div className="text-[11.5px] text-[var(--cv-ink-muted)]">Nothing submitted yet.</div>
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
          </div>

          <div className="space-y-2 border-t border-[var(--cv-rule)] pt-3">
            <div className="text-[12px] font-semibold">Access &amp; tokens</div>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] font-semibold text-[var(--cv-ink-muted)]">Granted scopes:</span>
              {ext.scopes.length === 0 && <span className="text-[11.5px] text-[var(--cv-ink-muted)]">none</span>}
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
                  void run("Trust level updated.", () => onUpdate(ext.id, { trust_level: next }));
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
                          onClick={() => void run("Token revoked.", () => onRevokeToken(ext.id, t.id))}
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

          <div className="space-y-2 border-t border-[var(--cv-rule)] pt-3">
              <div className="text-[12px] font-semibold">Settings</div>
              <ExtensionSettingsForm
                ext={ext}
                onSave={async (values) => {
                  await onUpdate(ext.id, { settings_values: values });
                }}
              />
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
            </div>

          <div className="space-y-2 border-t border-[var(--cv-rule)] pt-3">
            <div className="text-[12px] font-semibold">Manage</div>
            <div className="flex flex-wrap items-center gap-2">
              {!hideTypeActions && kind === "extension" && (
                <button type="button" className={btnNeutral} onClick={onOpenAddInstance}>
                  <Plus className="w-3.5 h-3.5" aria-hidden="true" />
                  Add instance
                </button>
              )}
              {!hideTypeActions && kind === "extension" && ext.manifest && Object.keys(ext.manifest).length > 0 && (
                <ManifestUpdateControl
                  ext={ext}
                  onPreview={onPreviewManifestUpdate}
                  onUpdate={onUpdateManifest}
                />
              )}
              {confirmRevoke ? (
                <>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void run("Extension revoked. Items already in To review stay there.", () =>
                        onRevoke(ext.id)
                      )
                    }
                    className="px-2.5 py-1.5 rounded-[2px] bg-[var(--cv-loss)] text-[var(--cv-loss-ink)] text-[12px] font-semibold"
                  >
                    Confirm revoke
                  </button>
                  <button type="button" onClick={() => setConfirmRevoke(false)} className={btnNeutral}>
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
                  Revoke extension
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {(msg || err) && (
        <div role={err ? "alert" : "status"} className={`text-[12px] ${err ? "text-[var(--cv-error)]" : "text-[var(--cv-ink-muted)]"}`}>
          {err || msg}
        </div>
      )}
    </article>
  );
}

function AssistantTokenRow({
  ext,
  onRevoke,
}: {
  ext: ExtensionDto;
  onRevoke: (id: string) => Promise<void>;
}) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const active = ext.tokens.find((t) => !t.revoked_at) || ext.tokens[0];
  const legacy = ext.id.startsWith("legacy-mcp-");
  return (
    <article className="cv-card p-3.5 flex flex-wrap items-start justify-between gap-2">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-1.5">
          <h3 className="text-[13px] font-semibold break-words">{ext.name}</h3>
          <span className="font-mono-code text-[11px] text-[var(--cv-ink-muted)]">{ext.id}</span>
          {legacy && <span className="text-[11px] text-[var(--cv-ink-muted)]">Created before scoped tokens</span>}
        </div>
        <div className="text-[11.5px] text-[var(--cv-ink-muted)] flex flex-wrap gap-x-2 gap-y-0.5">
          {active ? (
            <>
              <span className="font-mono-code">{active.token_prefix}…</span>
              <span>
                {active.expires_at ? `expires ${formatIstDate(active.expires_at)}` : "no expiry"}
              </span>
              <span>
                {active.last_used_at ? `used ${formatIst(active.last_used_at)}` : "not used yet"}
              </span>
            </>
          ) : (
            <span>No active token</span>
          )}
          <span>{ext.scopes.length} read scope{ext.scopes.length === 1 ? "" : "s"}</span>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {confirm ? (
          <>
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setErr(null);
                try {
                  await onRevoke(ext.id);
                } catch (e) {
                  setErr(e instanceof Error ? e.message : "Could not revoke.");
                } finally {
                  setBusy(false);
                  setConfirm(false);
                }
              }}
              className="px-2.5 py-1.5 rounded-[2px] bg-[var(--cv-loss)] text-[var(--cv-loss-ink)] text-[12px] font-semibold"
            >
              Confirm revoke
            </button>
            <button type="button" onClick={() => setConfirm(false)} className={btnNeutral}>
              Cancel
            </button>
          </>
        ) : (
          <button
            type="button"
            onClick={() => setConfirm(true)}
            className="inline-flex items-center gap-1 text-[12px] text-[var(--cv-loss)] font-semibold hover:underline"
          >
            <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
            Revoke
          </button>
        )}
      </div>
      {err && (
        <div role="alert" className="w-full text-[12px] text-[var(--cv-error)]">
          {err}
        </div>
      )}
    </article>
  );
}

function TypeGroupHeader({
  ext,
  count,
  onOpenAddInstance,
  onPreviewManifestUpdate,
  onUpdateManifest,
}: {
  ext: ExtensionDto;
  count: number;
  onOpenAddInstance: () => void;
  onPreviewManifestUpdate: (
    id: string,
    toml: string
  ) => Promise<ManifestUpdatePreviewResponse>;
  onUpdateManifest: (
    id: string,
    toml: string,
    expectedManifestSha256?: string
  ) => Promise<void>;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
      <div>
        <h3 className="text-[13.5px] font-semibold">
          <span className="font-mono-code">{ext.type_id || ext.id}</span>{" "}
          <span className="font-normal text-[var(--cv-ink-muted)]">· {count} instances</span>
        </h3>
        <div className="text-[11.5px] text-[var(--cv-ink-muted)]">
          Each instance has its own token, scopes and settings. Manifest changes apply to all.
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={btnNeutral} onClick={onOpenAddInstance}>
          <Plus className="w-3.5 h-3.5" aria-hidden="true" />
          Add instance
        </button>
        {ext.manifest && Object.keys(ext.manifest).length > 0 && (
          <ManifestUpdateControl
            ext={ext}
            onPreview={onPreviewManifestUpdate}
            onUpdate={onUpdateManifest}
          />
        )}
      </div>
    </div>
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
  onPreviewExtensionManifest: (
    id: string,
    toml: string
  ) => Promise<ManifestUpdatePreviewResponse>;
  onUpdateExtensionManifest: (
    id: string,
    toml: string,
    expectedManifestSha256?: string
  ) => Promise<void>;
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
  onPreviewExtensionManifest,
  onUpdateExtensionManifest,
  onResumeExtension,
  onRevokeExtension,
  onRevokeExtensionToken,
  onInvokeExtensionAction,
  onRefresh,
  setErrMsg,
  setStatusMsg,
}) => {
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [addPanel, setAddPanel] = useState<{
    mode: AddMode;
    sourceExt?: ExtensionDto;
    key: number;
  } | null>(null);
  const [revokedOpen, setRevokedOpen] = useState(false);
  const [clientSetupOpen, setClientSetupOpen] = useState(false);
  const autoExpanded = useRef<Set<string>>(new Set());
  const openReview = useContext(OpenInboxReviewContext);
  const { copied: mcpCopied, failed: mcpFailed, copy: copyMcp } = useCopy();

  const nonRevoked = useMemo(() => extensions.filter((e) => !e.revoked_at), [extensions]);
  const revoked = useMemo(() => extensions.filter((e) => !!e.revoked_at), [extensions]);
  const assistants = useMemo(() => nonRevoked.filter((e) => connectionKind(e) === "assistant"), [nonRevoked]);
  const regular = useMemo(() => nonRevoked.filter((e) => connectionKind(e) !== "assistant"), [nonRevoked]);
  const pausedCount = useMemo(
    () =>
      nonRevoked.filter(
        (e) => !!e.paused_at || e.tokens.some((t) => !t.revoked_at && !!t.paused_at)
      ).length,
    [nonRevoked]
  );

  useEffect(() => {
    const attention = extensions.find(
      (e) =>
        !e.revoked_at &&
        (e.paused_at ||
          e.tokens.some((t) => !t.revoked_at && t.paused_at) ||
          e.pending_scopes.length > 0 ||
          e.quiet) &&
        !autoExpanded.current.has(e.id)
    );
    if (attention) {
      autoExpanded.current.add(attention.id);
      setExpandedId(attention.id);
    }
  }, [extensions]);

  useEffect(() => {
    if (!expandedId) return;
    const card = document.querySelector(`[data-connection-id="${expandedId}"]`);
    if (card) card.scrollIntoView({ block: "nearest" });
  }, [expandedId]);

  const openAdd = (mode: AddMode, sourceExt?: ExtensionDto) => {
    setAddPanel({ mode, sourceExt, key: Date.now() });
  };

  const regularGroups = useMemo(() => {
    const map = new Map<string, ExtensionDto[]>();
    for (const ext of regular) {
      const key = ext.type_id || ext.id;
      map.set(key, [...(map.get(key) || []), ext]);
    }
    return Array.from(map.entries());
  }, [regular]);

  if (sampleMode) {
    return (
      <div role="note" className="cv-card p-5 space-y-2">
        <h2 className="text-[16px] font-semibold">Connections</h2>
        <p className="text-[12.5px] text-[var(--cv-ink-muted)] leading-relaxed">
          Extensions, action buttons and tokens apply to your real installation, so they are not editable while sample data is active. Switch back to your real data to add or manage connections.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="cv-card p-5 space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-[16px] font-semibold">Connections</h2>
            <p className="text-[12.5px] text-[var(--cv-ink-muted)] mt-1 leading-relaxed">
              Connect extensions and AI assistants to Chavanni. Each connection has its own token and only does what its scopes allow; writes wait in Inbox → To review.
            </p>
          </div>
          <button type="button" onClick={() => openAdd("choose")} className={btnPrimary}>
            <Plus className="w-3.5 h-3.5" aria-hidden="true" />
            Add connection
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <span className="text-[var(--cv-ink-muted)]">
            {nonRevoked.length} active connection{nonRevoked.length === 1 ? "" : "s"}
            {pausedCount > 0 ? ` · ${pausedCount} paused` : ""}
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
          <button type="button" onClick={() => void onRefresh()} className="inline-flex items-center gap-1 text-[12px] text-[var(--cv-accent)] hover:underline">
            <RefreshCw className="w-3 h-3" aria-hidden="true" />
            Refresh
          </button>
        </div>
        {pausedCount > 0 && (
          <div className="p-2.5 rounded-[2px] border border-[var(--cv-warning)]/60 bg-[var(--cv-warning-soft)] text-[12px] text-[var(--cv-warning)]">
            {pausedCount} connection{pausedCount === 1 ? "" : "s"} paused after a restore. Open the connection and press Resume.
          </div>
        )}
      </div>

      <section className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="text-[16px] font-semibold">Extensions <span className="font-mono-code text-[12px] font-normal text-[var(--cv-ink-muted)]">({regular.length})</span></h2>
            <p className="text-[12px] text-[var(--cv-ink-muted)]">Plugins, custom scripts and their instances connected to Chavanni.</p>
          </div>
          <button type="button" onClick={() => openAdd("manifest")} className={btnNeutral}>
            <Plus className="w-3.5 h-3.5" aria-hidden="true" />
            Add extension
          </button>
        </div>
        {regular.length === 0 ? (
          <div className="cv-card p-5 text-[12.5px] text-[var(--cv-ink-muted)]">
            No extensions connected yet. Use <strong>Add connection</strong> to connect an extension from its manifest or create a script token.
          </div>
        ) : (
          <div className="space-y-4">
            {regularGroups.map(([typeKey, items]) => {
              const grouped = items.length > 1;
              const first = items[0];
              return (
                <div key={typeKey} className="space-y-2">
                  {grouped && (
                    <TypeGroupHeader
                      ext={first}
                      count={items.length}
                      onOpenAddInstance={() => openAdd("instance", first)}
                      onPreviewManifestUpdate={onPreviewExtensionManifest}
                      onUpdateManifest={onUpdateExtensionManifest}
                    />
                  )}
                  {items.map((ext) => (
                    <ExtensionRow
                      key={ext.id}
                      ext={ext}
                      pans={pans}
                      expanded={expandedId === ext.id}
                      onToggle={() => setExpandedId((cur) => (cur === ext.id ? null : ext.id))}
                      onOpenAddInstance={() => openAdd("instance", ext)}
                      onUpdate={onUpdateExtension}
                      onPreviewManifestUpdate={onPreviewExtensionManifest}
                      onUpdateManifest={onUpdateExtensionManifest}
                      onResume={onResumeExtension}
                      onRevoke={onRevokeExtension}
                      onRevokeToken={onRevokeExtensionToken}
                      onInvokeAction={onInvokeExtensionAction}
                      hideTypeActions={grouped}
                    />
                  ))}
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="text-[16px] font-semibold">AI assistants (MCP) <span className="font-mono-code text-[12px] font-normal text-[var(--cv-ink-muted)]">({assistants.length})</span></h2>
            <p className="text-[12px] text-[var(--cv-ink-muted)]">Read-only tokens and network MCP access for AI clients.</p>
          </div>
          <button type="button" onClick={() => openAdd("assistant")} className={btnNeutral}>
            <Plus className="w-3.5 h-3.5" aria-hidden="true" />
            Create assistant token
          </button>
        </div>
        <div className="cv-card p-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[13px] font-semibold">Network MCP server</div>
            <div className="text-[11.5px] text-[var(--cv-ink-muted)] mt-0.5">
              Endpoint <span className="font-mono-code text-[var(--cv-ink)]">{summary?.mcp_http_url || "/mcp"}</span>
              {summary?.mcp_http_enabled ? " · enabled" : " · disabled"}
            </div>
          </div>
          <ToggleSwitch
            checked={!!summary?.mcp_http_enabled}
            label={summary?.mcp_http_enabled ? "Network MCP enabled" : "Network MCP disabled"}
            ariaLabel="Toggle Network Streamable HTTP MCP"
            onChange={async (nextBool) => {
              setErrMsg(null);
              try {
                await onUpdatePreferences({ mcp_http_enabled: nextBool ? "true" : "false" });
                setStatusMsg(nextBool ? "Network Streamable HTTP MCP enabled." : "Network Streamable HTTP MCP disabled.");
              } catch (err) {
                setErrMsg(err instanceof Error ? err.message : "Failed to update preference");
              }
            }}
          />
        </div>
        {assistants.length > 0 && (
          <div className="space-y-2">
            {assistants.map((ext) => (
              <AssistantTokenRow key={ext.id} ext={ext} onRevoke={onRevokeExtension} />
            ))}
          </div>
        )}
        <div className="cv-card p-4 space-y-2.5">
          <button
            type="button"
            aria-expanded={clientSetupOpen}
            onClick={() => setClientSetupOpen((v) => !v)}
            className="text-[13px] font-semibold text-[var(--cv-accent)] hover:underline"
          >
            {clientSetupOpen ? "Hide" : "Show"} MCP client setup
          </button>
          {clientSetupOpen && (
            <SettingsMcpConfig
              httpConfigSnippet={httpConfigSnippet}
              stdioConfigSnippet={stdioConfigSnippet}
              copiedKey={mcpCopied}
              copyFailedKey={mcpFailed}
              copyText={copyMcp}
            />
          )}
        </div>
      </section>

      {revoked.length > 0 && (
        <section className="cv-card p-4">
          <button
            type="button"
            aria-expanded={revokedOpen}
            onClick={() => setRevokedOpen((v) => !v)}
            className="text-[13px] font-semibold"
          >
            {revokedOpen ? "Hide" : "Show"} revoked connections ({revoked.length})
          </button>
          {revokedOpen && (
            <ul className="mt-2 space-y-1">
              {revoked.map((ext) => (
                <li key={ext.id} className="text-[11.5px] text-[var(--cv-ink-muted)]">
                  <span className="font-semibold text-[var(--cv-ink)]">{ext.name}</span> · <span className="font-mono-code">{ext.id}</span> · revoked {ext.revoked_at ? formatIstDate(ext.revoked_at) : ""}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {addPanel && (
        <AddConnectionPanel
          key={addPanel.key}
          mode={addPanel.mode}
          sourceExt={addPanel.sourceExt}
          pans={pans}
          httpConfigSnippet={httpConfigSnippet}
          stdioConfigSnippet={stdioConfigSnippet}
          onPreviewManifest={onPreviewManifest}
          onCreate={onCreateExtension}
          onAddInstance={onAddExtensionInstance}
          onClose={() => setAddPanel(null)}
          onDone={(createdId) => {
            setAddPanel(null);
            if (createdId) setExpandedId(createdId);
          }}
        />
      )}
    </div>
  );
};
