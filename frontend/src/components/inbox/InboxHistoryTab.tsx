import { RotateCcw, Undo2 } from "lucide-react";
import React, { useCallback, useEffect, useState } from "react";
import { formatIst, formatIstDate } from "../../lib/istDate";
import { ApiError, apiJson } from "../../lib/api";
import {
  changeStatusLabel,
  changeTitle,
  reviewStatusLabel,
  type ReviewItemDto,
} from "../../lib/extensions";
import type { ImportFileDto, UndoResult } from "../../lib/inbox";
import type { InboxImportState } from "../../hooks/useInboxImport";
import { InboxErrorBanner } from "./InboxErrorBanner";
import { sourceKindLabel } from "../../lib/sourceLabels";
import { maskPanText } from "../../lib/pan";

function isPasswordRequired(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    err.status === 400 &&
    /password/i.test(err.message)
  );
}

export const InboxHistoryTab: React.FC<{
  s: InboxImportState;
  imports: ImportFileDto[];
  onReverseImport: (importId: number) => Promise<UndoResult>;
  onShowUpload?: () => void;
  onChanged?: () => Promise<void> | void;
}> = ({ s, imports, onReverseImport, onShowUpload, onChanged }) => {
  const {
    error,
    setError,
    confirmReverseId,
    setConfirmReverseId,
    undoResult,
    setUndoResult,
    startReread,
  } = s;
  const [rereadPromptId, setRereadPromptId] = useState<number | null>(null);
  const [rereadPassword, setRereadPassword] = useState("");
  const [rereadBusy, setRereadBusy] = useState(false);
  const [changes, setChanges] = useState<ReviewItemDto[]>([]);
  const [statementHistory, setStatementHistory] = useState<ReviewItemDto[]>([]);
  const [changeBusy, setChangeBusy] = useState<number | null>(null);
  const [changeError, setChangeError] = useState<string | null>(null);
  const [confirmUndoId, setConfirmUndoId] = useState<number | null>(null);
  const [changeNotice, setChangeNotice] = useState<string | null>(null);

  const loadChanges = useCallback(async () => {
    try {
      const [changeRes, statementRes] = await Promise.all([
        apiJson<{ items: ReviewItemDto[] }>(
          "/api/inbox/review?include_history=true&kind=change_set"
        ),
        apiJson<{ items: ReviewItemDto[] }>(
          "/api/inbox/review?include_history=true&kind=statement&origin=extension"
        ),
      ]);
      setChanges(changeRes.items.filter((it) => it.status !== "needs_review"));
      setStatementHistory(
        statementRes.items.filter((it) =>
          ["applied", "rejected", "withdrawn", "expired", "undone"].includes(it.status)
        )
      );
      setChangeError(null);
    } catch {
      // The import history still works when the change list cannot be read.
    }
  }, []);

  useEffect(() => {
    void loadChanges();
  }, [loadChanges]);

  const undoChange = async (id: number) => {
    setChangeBusy(id);
    setChangeError(null);
    try {
      await apiJson(`/api/inbox/review/${id}/undo`, { method: "POST" });
      setConfirmUndoId(null);
      setChangeNotice("Change undone as one unit.");
      await loadChanges();
      await onChanged?.();
    } catch (err) {
      setChangeError(err instanceof Error ? err.message : "Could not undo the change.");
    } finally {
      setChangeBusy(null);
    }
  };

  const doReread = async (impId: number, password?: string) => {
    setError(null);
    setRereadBusy(true);
    try {
      await startReread(impId, password);
      setRereadPromptId(null);
      setRereadPassword("");
      onShowUpload?.();
    } catch (err) {
      if (isPasswordRequired(err)) {
        setRereadPromptId(impId);
      } else {
        setError(err instanceof Error ? err.message : "Could not read the saved file again");
      }
    } finally {
      setRereadBusy(false);
    }
  };

  return (
    <div className="space-y-3">
      <InboxErrorBanner error={error} />
      {undoResult && (
        <div
          role="status"
          className="p-3 rounded-[2px] border border-[var(--cv-warning)] bg-[var(--cv-warning-soft)] text-[13px] space-y-2"
        >
          <p className="font-semibold">
            The import was undone: {undoResult.reversed_events} event
            {undoResult.reversed_events === 1 ? "" : "s"} reversed, {undoResult.restored_events} event
            {undoResult.restored_events === 1 ? "" : "s"} restored.
          </p>
          <p className="text-[var(--cv-ink-muted)]">
            Undo reverses only the import's ledger rows. People, accounts and instruments created
            by the import stay.
          </p>
          {undoResult.decisions.length > 0 ? (
            <>
              <p className="font-semibold">
                {undoResult.decisions.length === 1
                  ? "One thing was decided for you, because nobody was asked about it:"
                  : `${undoResult.decisions.length} things were decided for you, because nobody was asked about them:`}
              </p>
              <ul className="space-y-2">
                {undoResult.decisions.map((d, i) => (
                  <li key={`${d.import_file_id}-${i}`} className="break-words">
                    <span>{maskPanText(d.what_was_done)}</span>{" "}
                    <span className="text-[var(--cv-ink-muted)]">{maskPanText(d.if_wrong)}</span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="text-[var(--cv-ink-muted)]">No other decisions were needed.</p>
          )}
          <button
            type="button"
            onClick={() => setUndoResult(null)}
            className="px-2 py-0.5 rounded-[2px] border border-[var(--cv-rule)] text-[12px]"
          >
            Dismiss
          </button>
        </div>
      )}
      {imports.length === 0 ? (
        <div className="cv-card p-5 text-center text-[12.5px] text-[var(--cv-ink-muted)] leading-relaxed">
          No statements imported yet. Import a CAS PDF or broker tradebook above and it will be
          listed here with what it added and an option to reverse it.
        </div>
      ) : (
        <div className="cv-card overflow-x-auto" tabIndex={0}>
          <table className="cv-ledger-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Filename</th>
                <th>Source</th>
                <th>Imported at</th>
                <th className="num">Events</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {imports.map((imp) => (
                <tr key={imp.id}>
                  <td className="font-mono-code">#{imp.id}</td>
                  <td className="font-semibold">{maskPanText(imp.filename)}</td>
                  <td>{sourceKindLabel(imp.source_kind)}</td>
                  <td className="font-mono-code text-[12px]">
                    {formatIst(imp.imported_at)}
                  </td>
                  <td className="num">{imp.event_count}</td>
                  <td>
                    <span
                      className={`px-1.5 py-0.5 text-[11px] rounded-[2px] border font-semibold ${
                        imp.status === "committed"
                          ? "border-[var(--cv-gain)]/40 bg-[var(--cv-gain-soft)] text-[var(--cv-gain)]"
                          : "border-[var(--cv-rule)] bg-[var(--cv-surface)] text-[var(--cv-ink-muted)]"
                      }`}
                    >
                      {imp.status}
                    </span>
                  </td>
                  <td>
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {imp.status === "committed" &&
                          (confirmReverseId === imp.id ? (
                            <span className="inline-flex items-center gap-1.5 text-[11px]">
                              <button
                                type="button"
                                onClick={async () => {
                                  setError(null);
                                  setUndoResult(null);
                                  try {
                                    setUndoResult(await onReverseImport(imp.id));
                                  } catch (err) {
                                    setError(
                                      err instanceof Error ? err.message : "Failed to reverse import"
                                    );
                                  } finally {
                                    setConfirmReverseId(null);
                                  }
                                }}
                                className="px-2 py-0.5 rounded-[2px] bg-[var(--cv-loss)] text-[var(--cv-loss-ink)] font-semibold"
                              >
                                Reverse import
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirmReverseId(null)}
                                className="px-2 py-0.5 rounded-[2px] border border-[var(--cv-rule)]"
                              >
                                Cancel
                              </button>
                            </span>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmReverseId(imp.id)}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[2px] border border-[var(--cv-rule)] text-[12px] hover:border-[var(--cv-loss)] hover:text-[var(--cv-loss)]"
                            >
                              <RotateCcw className="w-3 h-3" />
                              <span>Reverse</span>
                            </button>
                          ))}
                        <button
                          type="button"
                          disabled={rereadBusy}
                          onClick={() => void doReread(imp.id)}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[2px] border border-[var(--cv-rule)] text-[12px] hover:border-[var(--cv-accent)] hover:text-[var(--cv-accent)] disabled:opacity-50"
                        >
                          Read this file again
                        </button>
                      </div>
                      {rereadPromptId === imp.id && (
                        <div className="p-2 rounded-[2px] border border-[var(--cv-warning)] bg-[var(--cv-warning-soft)] text-[11px] space-y-1">
                          <div>This PDF is locked. Enter its password to read it again.</div>
                          <div className="flex items-center gap-1.5">
                            <input
                              type="password"
                              aria-label={`PDF password for ${maskPanText(imp.filename)}`}
                              value={rereadPassword}
                              onChange={(e) => setRereadPassword(e.target.value)}
                              className="w-36 px-1.5 py-0.5 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)]"
                            />
                            <button
                              type="button"
                              disabled={rereadBusy}
                              onClick={() => void doReread(imp.id, rereadPassword)}
                              className="px-2 py-0.5 rounded-[2px] bg-[var(--cv-accent)] text-[var(--cv-accent-ink)] font-semibold"
                            >
                              Read with password
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setRereadPromptId(null);
                                setRereadPassword("");
                              }}
                              className="px-2 py-0.5 rounded-[2px] border border-[var(--cv-rule)]"
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {statementHistory.length > 0 && (
        <div className="cv-card p-4 space-y-2.5">
          <div>
            <h2 className="text-[14px] font-semibold">Extension statement deliveries</h2>
            <p className="text-[12px] text-[var(--cv-ink-muted)]">
              Outcomes of statements sent by extensions; committed files also appear in the table
              above.
            </p>
          </div>
          <div className="overflow-x-auto border border-[var(--cv-rule)] rounded-[2px]" tabIndex={0}>
            <table className="cv-ledger-table cv-ledger-table-compact text-[12px]">
              <thead>
                <tr>
                  <th>Statement</th>
                  <th>From</th>
                  <th>Status</th>
                  <th>Decided</th>
                  <th>Receipt</th>
                </tr>
              </thead>
              <tbody>
                {statementHistory.map((it) => (
                  <tr key={it.id}>
                    <td className="font-semibold break-words">{it.filename || "Statement"}</td>
                    <td>{it.extension_name}</td>
                    <td>
                      <span className="px-1.5 py-0.5 rounded-[2px] border border-[var(--cv-rule)] text-[11px] font-semibold">
                        {reviewStatusLabel(it.status)}
                      </span>
                    </td>
                    <td className="font-mono-code text-[11.5px]">
                      {it.decided_at ? formatIstDate(it.decided_at) : "—"}
                    </td>
                    <td className="font-mono-code text-[11px]">{it.receipt_id || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {(changes.length > 0 || changeError) && (
        <div className="cv-card p-4 space-y-2.5">
          <div>
            <h2 className="text-[14px] font-semibold">Extension change proposals</h2>
            <p className="text-[12px] text-[var(--cv-ink-muted)]">
              Applied proposals undo as one unit; rejected and expired ones stay for the record.
            </p>
          </div>
          {changeError && (
            <div role="alert" className="text-[12px] text-[var(--cv-error)]">
              {changeError}
            </div>
          )}
          {changeNotice && (
            <div role="status" className="text-[12px] text-[var(--cv-ink-muted)]">
              {changeNotice}
            </div>
          )}
          <div className="overflow-x-auto border border-[var(--cv-rule)] rounded-[2px]" tabIndex={0}>
            <table className="cv-ledger-table cv-ledger-table-compact text-[12px]">
              <thead>
                <tr>
                  <th>Proposal</th>
                  <th>From</th>
                  <th>Status</th>
                  <th>Decided</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {changes.map((c) => (
                  <tr key={c.id}>
                    <td className="font-semibold break-words">
                      {c.change ? changeTitle(c.change) : `Change #${c.id}`}
                    </td>
                    <td>{c.extension_name}</td>
                    <td>
                      <span className="px-1.5 py-0.5 rounded-[2px] border border-[var(--cv-rule)] text-[11px] font-semibold">
                        {c.change ? changeStatusLabel(c.change.status) : changeStatusLabel(c.status)}
                      </span>
                    </td>
                    <td className="font-mono-code text-[11.5px]">
                      {c.decided_at ? formatIstDate(c.decided_at) : "—"}
                    </td>
                    <td>
                      {c.status === "applied" ? (
                        confirmUndoId === c.id ? (
                          <span className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={changeBusy === c.id}
                              onClick={() => void undoChange(c.id)}
                              className="px-2 py-0.5 rounded-[2px] bg-[var(--cv-loss)] text-white text-[11.5px] font-semibold"
                            >
                              {changeBusy === c.id ? "Undoing…" : "Confirm undo"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmUndoId(null)}
                              className="px-1.5 py-0.5 rounded-[2px] border border-[var(--cv-rule)] text-[11.5px]"
                            >
                              Cancel
                            </button>
                          </span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmUndoId(c.id)}
                            className="inline-flex items-center gap-1 text-[12px] font-semibold text-[var(--cv-accent)] hover:underline disabled:opacity-50"
                          >
                            <Undo2 className="w-3.5 h-3.5" aria-hidden="true" />
                            <span>Undo</span>
                          </button>
                        )
                      ) : (
                        <span className="text-[var(--cv-ink-muted)]">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
