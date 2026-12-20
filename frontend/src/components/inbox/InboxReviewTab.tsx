import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ClipboardCheck,
  FileText,
  GitPullRequest,
  RefreshCw,
  ShieldCheck,
  Upload,
  XCircle,
} from "lucide-react";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { apiJson } from "../../lib/api";
import type { InboxImportState } from "../../hooks/useInboxImport";
import type { AccountDto, PanDto } from "../../lib/inbox";
import {
  changeStatusLabel,
  changeTitle,
  formatDecimalText,
  operationSummary,
  reviewStatusLabel,
  statementSummaryText,
  type ReviewItemDto,
} from "../../lib/extensions";
import { Money } from "../money/Money";
import { formatIstDate } from "../../lib/istDate";
import { maskPanText } from "../../lib/pan";
import { InboxErrorBanner } from "./InboxErrorBanner";
import { InboxPreview } from "./InboxPreview";

function isPasswordError(err: unknown): boolean {
  return err instanceof Error && /password/i.test(err.message);
}

function statusTone(status: string): string {
  if (status === "failed" || status === "recovery" || status === "rejected" || status === "undone") {
    return "border-[var(--cv-loss)]/50 bg-[var(--cv-loss-soft)] text-[var(--cv-loss)]";
  }
  if (status === "applied") {
    return "border-[var(--cv-gain)]/40 bg-[var(--cv-gain-soft)] text-[var(--cv-gain)]";
  }
  if (status === "expired" || status === "withdrawn") {
    return "border-[var(--cv-rule)] bg-[var(--cv-surface-sunken)] text-[var(--cv-ink-muted)]";
  }
  return "border-[var(--cv-warning)]/50 bg-[var(--cv-warning-soft)] text-[var(--cv-warning)]";
}

function canBulkApprove(item: ReviewItemDto): boolean {
  if (item.status !== "needs_review") return false;
  if (item.kind === "change_set") {
    const ch = item.change;
    if (!ch || ch.requires_choice || ch.stale) return false;
    if ((ch.preview?.warnings ?? []).length > 0) return false;
    const quotes = ch.evidence?.quotes ?? [];
    return quotes.every((q) => q.verified);
  }
  const summary = item.summary || {};
  return summary.clean === true && summary.parse_status === "ready";
}

function EvidenceBlock({ item }: { item: ReviewItemDto }) {
  const ev = item.change?.evidence;
  if (!ev) return null;
  const quotes = ev.quotes ?? [];
  const producers = ev.producers ?? [];
  if (!ev.source_url && !ev.source_name && quotes.length === 0 && producers.length === 0) return null;
  return (
    <div className="rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] p-2.5 space-y-1.5 text-[12px]">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[var(--cv-ink-muted)]">
        {producers.length > 0 && (
          <span>
            Proposed by{" "}
            <span className="font-semibold text-[var(--cv-ink)]">
              {producers.map((p) => p.name || p.id).join(", ")}
            </span>
          </span>
        )}
        {ev.source_name && <span>Source: {ev.source_name}</span>}
        {ev.source_url && (
          <a
            href={ev.source_url}
            target="_blank"
            rel="noreferrer noopener"
            className="text-[var(--cv-accent)] hover:underline"
          >
            Open source
          </a>
        )}
      </div>
      {quotes.length > 0 && (
        <ul className="space-y-1">
          {quotes.map((q, idx) => (
            <li key={idx} className="flex items-start gap-1.5">
              <span
                className={`mt-0.5 inline-flex items-center gap-1 px-1.5 py-0.5 rounded-[2px] border text-[10.5px] font-semibold whitespace-nowrap ${
                  q.verified
                    ? "border-[var(--cv-gain)]/40 bg-[var(--cv-gain-soft)] text-[var(--cv-gain)]"
                    : "border-[var(--cv-warning)]/50 bg-[var(--cv-warning-soft)] text-[var(--cv-warning)]"
                }`}
              >
                {q.verified ? (
                  <CheckCircle2 className="w-3 h-3" aria-hidden="true" />
                ) : (
                  <AlertTriangle className="w-3 h-3" aria-hidden="true" />
                )}
                {q.verified ? "Verified" : "Unverified — not in source"}
              </span>
              <span className="text-[var(--cv-ink)] break-words">
                “{q.text}”{q.document ? <span className="text-[var(--cv-ink-muted)]"> — {q.document}</span> : null}
              </span>
            </li>
          ))}
        </ul>
      )}
      {quotes.length > 0 && (
        <p className="text-[11px] text-[var(--cv-ink-muted)]">
          Quotes are checked word-for-word against the supplied source document.
        </p>
      )}
    </div>
  );
}

function ChangePreviewBlock({ item, privacy }: { item: ReviewItemDto; privacy: boolean }) {
  const ch = item.change;
  if (!ch) return null;
  const accounts = ch.preview?.accounts ?? [];
  const warnings = ch.preview?.warnings ?? [];
  return (
    <div className="space-y-2">
      {accounts.length > 0 ? (
        <>
        <p className="text-[11px] text-[var(--cv-ink-muted)] sm:hidden">
          Swipe the table sideways to see cost before and after →
        </p>
        <div className="overflow-x-auto border border-[var(--cv-rule)] rounded-[2px]" tabIndex={0}>
          <table className="cv-ledger-table cv-ledger-table-compact text-[12px]">
            <thead>
              <tr>
                <th>Account</th>
                <th>Holding</th>
                <th className="num">Units before</th>
                <th className="num">Units after</th>
                <th className="num">Cost before</th>
                <th className="num">Cost after</th>
              </tr>
            </thead>
            <tbody>
              {accounts.map((a, idx) => (
                <tr key={`${a.account_id}-${a.instrument_id}-${idx}`}>
                  <td className="break-words">{maskPanText(a.account_label)}</td>
                  <td className="break-words">{maskPanText(a.instrument_name)}</td>
                  <td className="num font-mono-code">{formatDecimalText(a.units_before)}</td>
                  <td className="num font-mono-code font-semibold">{formatDecimalText(a.units_after)}</td>
                  <td className="num">
                    <Money value={a.cost_before} privacy={privacy} decimals={2} />
                  </td>
                  <td className="num">
                    <Money value={a.cost_after} privacy={privacy} decimals={2} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        </>
      ) : (
        <div className="text-[12px] text-[var(--cv-ink-muted)]">
          {ch.requires_choice
            ? "Choose an option above to preview how this changes each holding."
            : "This change does not alter holding units or cost."}
        </div>
      )}
      {warnings.length > 0 && (
        <ul className="space-y-1">
          {warnings.map((w, idx) => (
            <li
              key={idx}
              className="flex items-start gap-1.5 p-2 rounded-[2px] border border-[var(--cv-warning)]/60 bg-[var(--cv-warning-soft)] text-[12px]"
            >
              <AlertTriangle className="w-3.5 h-3.5 text-[var(--cv-warning)] shrink-0 mt-0.5" aria-hidden="true" />
              <span>{w.message}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export const InboxReviewTab: React.FC<{
  s: InboxImportState;
  items: ReviewItemDto[];
  pans: PanDto[];
  accounts: AccountDto[];
  privacy: boolean;
  focusId?: number | null;
  onRefresh: () => Promise<void> | void;
  onOpenUpload?: () => void;
}> = ({ s, items, pans, accounts, privacy, focusId = null, onRefresh, onOpenUpload }) => {
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [passwords, setPasswords] = useState<Record<number, string>>({});
  const [confirmReject, setConfirmReject] = useState<number | null>(null);
  const [choiceDraft, setChoiceDraft] = useState<Record<number, string>>({});
  const focusRef = useRef<HTMLLIElement | null>(null);
  const previewMode = s.batchItems.some((it) => it.reviewId != null);

  useEffect(() => {
    if (!focusId || previewMode) return;
    focusRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [focusId, previewMode, items.length]);

  useEffect(() => {
    setSelected((prev) => {
      const ids = new Set(items.filter(canBulkApprove).map((i) => i.id));
      return new Set(Array.from(prev).filter((id) => ids.has(id)));
    });
  }, [items]);

  const pending = useMemo(
    () => items.filter((it) => ["needs_review", "needs_info", "failed", "recovery"].includes(it.status)),
    [items]
  );
  const approvable = pending.filter(canBulkApprove);

  const openPreview = async (item: ReviewItemDto) => {
    if (!s.startReviewPreview) return;
    setLocalError(null);
    setNotice(null);
    try {
      await s.startReviewPreview(item.id, passwords[item.id] || "");
    } catch (err) {
      if (isPasswordError(err)) {
        setLocalError("Enter the statement password to open this preview.");
      } else {
        setLocalError(err instanceof Error ? err.message : "Could not open the preview.");
      }
      void onRefresh();
    }
  };

  const rejectItem = async (id: number) => {
    setBusy(`reject-${id}`);
    setLocalError(null);
    try {
      await apiJson(`/api/inbox/review/${id}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      setConfirmReject(null);
      setNotice("Rejected.");
      await onRefresh();
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Could not reject the item.");
    } finally {
      setBusy(null);
    }
  };

  const refreshChange = async (item: ReviewItemDto, choice?: string) => {
    setBusy(`refresh-${item.id}`);
    setLocalError(null);
    try {
      const body: Record<string, unknown> = {};
      if (choice) body.owner_choice_value = choice;
      await apiJson(`/api/inbox/review/${item.id}/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      await onRefresh();
    } catch (err) {
      setChoiceDraft((prev) => ({
        ...prev,
        [item.id]: item.change?.owner_choice_value ?? "",
      }));
      setLocalError(err instanceof Error ? err.message : "Could not refresh the preview.");
    } finally {
      setBusy(null);
    }
  };

  const approveChange = async (item: ReviewItemDto, choiceValue: string) => {
    setBusy(`approve-${item.id}`);
    setLocalError(null);
    try {
      const body: Record<string, unknown> = {
        preview_revision: item.change?.preview_revision ?? "",
      };
      if (item.change?.owner_choice && choiceValue) body.owner_choice_value = choiceValue;
      await apiJson(`/api/inbox/review/${item.id}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      setNotice("Applied.");
      await onRefresh();
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Could not apply the change.");
      await onRefresh();
    } finally {
      setBusy(null);
    }
  };

  const bulk = async (kind: "approve" | "reject") => {
    const ids = Array.from(selected);
    if (ids.length === 0) return;
    setBusy(`bulk-${kind}`);
    setLocalError(null);
    setNotice(null);
    try {
      const revisions: Record<string, string> = {};
      if (kind === "approve") {
        for (const item of items) {
          if (selected.has(item.id) && item.change?.preview_revision) {
            revisions[String(item.id)] = item.change.preview_revision;
          }
        }
      }
      const res = await apiJson<{
        approved?: Array<{ id: number }>;
        rejected?: number;
        errors?: Array<{ id: number; error: string }>;
      }>(`/api/inbox/review/bulk-${kind}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(kind === "approve" ? { ids, revisions } : { ids }),
      });
      const ok = kind === "approve" ? res.approved?.length ?? 0 : res.rejected ?? 0;
      const errors = res.errors ?? [];
      setNotice(
        errors.length > 0
          ? `${ok} item${ok === 1 ? "" : "s"} done; ${errors.length} could not be approved: ${errors
              .map((e) => e.error)
              .join("; ")}`
          : `${ok} item${ok === 1 ? "" : "s"} ${kind === "approve" ? "approved" : "rejected"}.`
      );
      setSelected(new Set());
      await onRefresh();
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Bulk action failed.");
    } finally {
      setBusy(null);
    }
  };

  if (previewMode) {
    return (
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => {
              s.clearAllFiles();
              setNotice(null);
              void onRefresh();
            }}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface-raised)] text-[12.5px] font-semibold hover:border-[var(--cv-accent)]"
          >
            <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Back to To review</span>
          </button>
          {s.previewing && (
            <span role="status" className="text-[12px] text-[var(--cv-ink-muted)]">
              {s.stepText || "Reading…"}
            </span>
          )}
        </div>
        <InboxErrorBanner error={localError ?? s.error} />
        <InboxPreview s={s} pans={pans} accounts={accounts} privacy={privacy} />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <InboxErrorBanner error={localError} />
      {notice && (
        <div
          role="status"
          className="p-2.5 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] text-[12.5px]"
        >
          {notice}
        </div>
      )}
      {pending.length === 0 ? (
        <div className="cv-card p-5 text-center space-y-3">
          <div className="mx-auto w-9 h-9 rounded-full inline-flex items-center justify-center bg-[var(--cv-gain-soft)] text-[var(--cv-gain)]">
            <ClipboardCheck className="w-5 h-5" aria-hidden="true" />
          </div>
          <div>
            <h2 className="text-[14px] font-semibold">Nothing waiting to review</h2>
            <p className="text-[12.5px] text-[var(--cv-ink-muted)] mt-1">
              Statements and proposed changes from extensions wait here. Manual uploads you finish
              or approve here stay in Import history.
            </p>
          </div>
          {onOpenUpload && (
            <button
              type="button"
              onClick={onOpenUpload}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[2px] bg-[var(--cv-accent)] text-[var(--cv-accent-ink)] text-[12.5px] font-semibold"
            >
              <Upload className="w-3.5 h-3.5" aria-hidden="true" />
              <span>Upload a statement</span>
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-[12.5px] text-[var(--cv-ink-muted)]">
              {pending.length} item{pending.length === 1 ? "" : "s"} waiting. Nothing changes until
              you approve.
            </div>
            {approvable.length > 0 && (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={selected.size === 0 || busy !== null}
                  onClick={() => void bulk("approve")}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[2px] bg-[var(--cv-accent)] text-[var(--cv-accent-ink)] text-[12px] font-semibold disabled:opacity-50"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
                  Approve selected ({selected.size})
                </button>
                <button
                  type="button"
                  disabled={selected.size === 0 || busy !== null}
                  onClick={() => void bulk("reject")}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[2px] border border-[var(--cv-rule-strong)] text-[12px] font-semibold disabled:opacity-50"
                >
                  <XCircle className="w-3.5 h-3.5" aria-hidden="true" />
                  Reject selected
                </button>
                <button
                  type="button"
                  onClick={() =>
                    setSelected(
                      selected.size === approvable.length
                        ? new Set()
                        : new Set(approvable.map((i) => i.id))
                    )
                  }
                  className="text-[12px] text-[var(--cv-accent)] hover:underline"
                >
                  {selected.size === approvable.length ? "Clear selection" : "Select all clean"}
                </button>
              </div>
            )}
          </div>

          <ul className="space-y-3">
            {pending.map((item) => {
              const isChange = item.kind === "change_set";
              const selectable = canBulkApprove(item);
              const parseStatus = String(item.summary?.parse_status || "");
              const change = item.change;
              const choiceValue =
                choiceDraft[item.id] ?? change?.owner_choice_value ?? "";
              const choiceMismatch =
                Boolean(change?.owner_choice) &&
                choiceValue !== (change?.owner_choice_value ?? "");
              return (
                <li
                  key={item.id}
                  ref={queueFocus(item, focusId, focusRef)}
                  className={`cv-card p-4 space-y-3 ${
                    focusId === item.id ? "border-[var(--cv-accent)]" : ""
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex items-start gap-2.5 min-w-0">
                      {selectable && (
                        <input
                          type="checkbox"
                          aria-label={`Select ${isChange ? changeTitle(change!) : item.filename || "statement"}`}
                          className="mt-1 h-6 w-6 shrink-0"
                          checked={selected.has(item.id)}
                          onChange={(e) =>
                            setSelected((prev) => {
                              const next = new Set(prev);
                              if (e.target.checked) next.add(item.id);
                              else next.delete(item.id);
                              return next;
                            })
                          }
                        />
                      )}
                      <span className="mt-0.5 text-[var(--cv-ink-muted)]" aria-hidden="true">
                        {isChange ? (
                          <GitPullRequest className="w-4 h-4" />
                        ) : (
                          <FileText className="w-4 h-4" />
                        )}
                      </span>
                      <div className="min-w-0">
                        <h3 className="text-[14px] font-semibold break-words">
                          {isChange && change ? changeTitle(change) : item.filename || "Statement"}
                        </h3>
                        <div className="text-[11.5px] text-[var(--cv-ink-muted)] flex flex-wrap items-center gap-x-1.5">
                          <span>{isChange ? "Change proposal" : "Statement"}</span>
                          <span>· from {item.extension_name}</span>
                          {item.extension_revoked && (
                            <span className="text-[var(--cv-loss)] font-semibold">
                              · revoked extension
                            </span>
                          )}
                          <span>· {formatIstDate(item.created_at)}</span>
                          {item.receipt_id && (
                            <span className="font-mono-code">· {item.receipt_id}</span>
                          )}
                        </div>
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {change?.stale && item.status === "needs_review" && (
                        <span className="px-1.5 py-0.5 rounded-[2px] border border-[var(--cv-warning)]/50 bg-[var(--cv-warning-soft)] text-[var(--cv-warning)] text-[10.5px] font-semibold">
                          Preview stale
                        </span>
                      )}
                      <span
                        className={`px-2 py-0.5 rounded-[2px] border text-[11px] font-semibold ${statusTone(item.status)}`}
                      >
                        {isChange && change
                          ? changeStatusLabel(change.status)
                          : reviewStatusLabel(item.status)}
                      </span>
                    </div>
                  </div>

                  {isChange && change ? (
                    <div className="space-y-2.5">
                      <EvidenceBlock item={item} />
                      {change.operations.length > 1 && (
                        <ul className="list-disc pl-5 text-[12px] text-[var(--cv-ink)] space-y-0.5">
                          {change.operations.map((op, idx) => (
                            <li key={idx} className="break-words">
                              {operationSummary(op, change)}
                            </li>
                          ))}
                        </ul>
                      )}
                      {item.status === "needs_review" && change.owner_choice && (
                        <div className="p-2.5 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)] space-y-1.5 text-[12.5px]">
                          <label className="block font-semibold" htmlFor={`choice-${item.id}`}>
                            {change.owner_choice.prompt}
                          </label>
                          <div className="flex flex-wrap items-center gap-2">
                            <select
                              id={`choice-${item.id}`}
                              value={choiceValue}
                              disabled={busy !== null}
                              onChange={(e) => {
                                const next = e.target.value;
                                setChoiceDraft((prev) => ({ ...prev, [item.id]: next }));
                                if (next) void refreshChange(item, next);
                              }}
                              className="px-2 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface)] text-[12.5px]"
                            >
                              <option value="">Choose…</option>
                              {change.owner_choice.options.map((o) => (
                                <option key={o.value} value={o.value}>
                                  {o.label}
                                </option>
                              ))}
                            </select>
                            {busy === `refresh-${item.id}` && (
                              <span className="text-[11.5px] text-[var(--cv-ink-muted)]">
                                Rebuilding preview…
                              </span>
                            )}
                          </div>
                        </div>
                      )}
                      {item.status === "needs_review" && change.stale && (
                        <div className="flex flex-wrap items-center gap-2 p-2.5 rounded-[2px] border border-[var(--cv-warning)]/60 bg-[var(--cv-warning-soft)] text-[12px]">
                          <AlertTriangle className="w-3.5 h-3.5 text-[var(--cv-warning)] shrink-0" aria-hidden="true" />
                          <span>
                            Your ledger changed since this preview was made. Refresh to see the
                            latest before and after.
                          </span>
                          <button
                            type="button"
                            disabled={busy !== null}
                            onClick={() => void refreshChange(item)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface-raised)] font-semibold disabled:opacity-50"
                          >
                            <RefreshCw className="w-3 h-3" aria-hidden="true" />
                            Refresh preview
                          </button>
                          {confirmReject === item.id ? (
                            <>
                              <button
                                type="button"
                                disabled={busy !== null}
                                onClick={() => void rejectItem(item.id)}
                                className="px-2.5 py-1 rounded-[2px] bg-[var(--cv-loss)] text-white text-[12px] font-semibold"
                              >
                                Confirm reject
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirmReject(null)}
                                className="px-2 py-1 rounded-[2px] border border-[var(--cv-rule)] text-[12px]"
                              >
                                Cancel
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmReject(item.id)}
                              className="px-2.5 py-1 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface-raised)] font-semibold"
                            >
                              Reject without refreshing
                            </button>
                          )}
                        </div>
                      )}
                      <ChangePreviewBlock item={item} privacy={privacy} />
                      {item.status === "needs_review" && !change.requires_choice && !change.stale && (
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            disabled={busy !== null || choiceMismatch}
                            onClick={() => void approveChange(item, choiceValue)}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[2px] bg-[var(--cv-accent)] text-[var(--cv-accent-ink)] text-[12.5px] font-semibold disabled:opacity-50"
                          >
                            <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />
                            {busy === `approve-${item.id}` ? "Applying…" : "Approve & apply"}
                          </button>
                          {confirmReject === item.id ? (
                            <>
                              <button
                                type="button"
                                disabled={busy !== null}
                                onClick={() => void rejectItem(item.id)}
                                className="px-3 py-1.5 rounded-[2px] bg-[var(--cv-loss)] text-white text-[12.5px] font-semibold"
                              >
                                Confirm reject
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirmReject(null)}
                                className="px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule)] text-[12.5px]"
                              >
                                Cancel
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmReject(item.id)}
                              className="px-3 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] text-[12.5px] font-semibold"
                            >
                              Reject
                            </button>
                          )}
                          {choiceMismatch && (
                            <span role="status" className="text-[11.5px] text-[var(--cv-warning)]">
                              Refresh the preview for the selected choice before applying.
                            </span>
                          )}
                        </div>
                      )}
                      {item.status === "needs_review" && change.requires_choice && (
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[12px] text-[var(--cv-ink-muted)]">
                            Approve becomes available after the choice above is made.
                          </span>
                          <button
                            type="button"
                            disabled={busy !== null}
                            onClick={() => void rejectItem(item.id)}
                            className="px-3 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] text-[12.5px] font-semibold"
                          >
                            Reject
                          </button>
                        </div>
                      )}
                      {item.status !== "needs_review" && (
                        <div className="text-[12px] text-[var(--cv-ink-muted)]">
                          Applied/rejected items stay in Import history; applied proposals can be
                          undone there as one change.
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="space-y-2.5">
                      <p className="text-[12.5px] text-[var(--cv-ink)]">
                        {statementSummaryText(item.summary || {})}
                      </p>
                      {item.status === "recovery" && (
                        <p className="text-[12px] text-[var(--cv-warning)]">
                          The staged file is missing from this data folder (for example after a
                          restore). Ask the extension to send it again, or reject this item.
                        </p>
                      )}
                      {(parseStatus === "needs_password" || item.status === "needs_review" || item.status === "needs_info") && (
                        <div className="flex flex-wrap items-end gap-2">
                          {parseStatus === "needs_password" && (
                            <label className="text-[12px] text-[var(--cv-ink-muted)]">
                              <span className="block mb-0.5">Statement password</span>
                              <input
                                type="password"
                                value={passwords[item.id] || ""}
                                onChange={(e) =>
                                  setPasswords((prev) => ({ ...prev, [item.id]: e.target.value }))
                                }
                                className="px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface)] text-[12.5px] w-[200px]"
                              />
                            </label>
                          )}
                          {item.status !== "recovery" && (
                            <button
                              type="button"
                              disabled={busy !== null || s.previewing}
                              onClick={() => void openPreview(item)}
                              className="px-3 py-1.5 rounded-[2px] bg-[var(--cv-accent)] text-[var(--cv-accent-ink)] text-[12.5px] font-semibold disabled:opacity-50"
                            >
                              {parseStatus === "needs_password" ? "Unlock preview" : "Open preview"}
                            </button>
                          )}
                          {confirmReject === item.id ? (
                            <>
                              <button
                                type="button"
                                disabled={busy !== null}
                                onClick={() => void rejectItem(item.id)}
                                className="px-3 py-1.5 rounded-[2px] bg-[var(--cv-loss)] text-white text-[12.5px] font-semibold"
                              >
                                Confirm reject
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirmReject(null)}
                                className="px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule)] text-[12.5px]"
                              >
                                Cancel
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmReject(item.id)}
                              className="px-3 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] text-[12.5px] font-semibold"
                            >
                              Reject
                            </button>
                          )}
                        </div>
                      )}
                      {item.status === "failed" && (
                        <div className="flex flex-wrap items-center gap-2">
                          {confirmReject === item.id ? (
                            <>
                              <button
                                type="button"
                                disabled={busy !== null}
                                onClick={() => void rejectItem(item.id)}
                                className="px-3 py-1.5 rounded-[2px] bg-[var(--cv-loss)] text-white text-[12.5px] font-semibold"
                              >
                                Confirm reject
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirmReject(null)}
                                className="px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule)] text-[12.5px]"
                              >
                                Cancel
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmReject(item.id)}
                              className="px-3 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] text-[12.5px] font-semibold"
                            >
                              Reject
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </div>
  );
};

function queueFocus(
  item: ReviewItemDto,
  focusId: number | null,
  ref: React.MutableRefObject<HTMLLIElement | null>
): React.Ref<HTMLLIElement> | undefined {
  return item.id === focusId ? ref : undefined;
}
