import { ExternalLink, Info, X } from "lucide-react";
import React, { useCallback, useContext, useEffect, useState } from "react";
import { apiJson } from "../../lib/api";
import {
  OpenInboxReviewContext,
  type ExtensionCardDto,
} from "../../lib/extensions";
import { formatIstDate } from "../../lib/istDate";
import { maskPanText } from "../../lib/pan";

export interface ExtensionCardsProps {
  attachType: "holding" | "account" | "page" | "reconcile";
  attachId?: string | number;
  privacy?: boolean;
  /** Compacts spacing where the card is embedded in a narrow panel. */
  compact?: boolean;
}

function safeText(text: string, privacy: boolean): string {
  return privacy ? maskPanText(text) : text;
}

export const ExtensionCards: React.FC<ExtensionCardsProps> = ({
  attachType,
  attachId,
  privacy = false,
  compact = false,
}) => {
  const openReview = useContext(OpenInboxReviewContext);
  const [cards, setCards] = useState<ExtensionCardDto[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const load = useCallback(async () => {
    const missingId = attachId === undefined || attachId === null || attachId === "";
    if (missingId && attachType !== "account") return;
    try {
      const qs = new URLSearchParams({ attach_type: attachType });
      if (!missingId) qs.set("attach_id", String(attachId));
      const rows = await apiJson<ExtensionCardDto[]>(`/api/extension-cards?${qs.toString()}`);
      setCards(rows);
      setError(null);
    } catch {
      // A card is optional context; never block the holding or page on it.
    }
  }, [attachType, attachId]);

  useEffect(() => {
    void load();
    const onFocus = () => void load();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [load]);

  const dismiss = async (id: number) => {
    setBusyId(id);
    try {
      await apiJson(`/api/extension-cards/${id}/dismiss`, { method: "POST" });
      setCards((prev) => prev.filter((c) => c.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not dismiss the card.");
    } finally {
      setBusyId(null);
    }
  };

  if (cards.length === 0 && !error) return null;

  return (
    <section
      className={compact ? "space-y-2" : "space-y-3"}
      aria-label="Extension cards"
    >
      {error && (
        <div role="alert" className="text-[12px] text-[var(--cv-error)]">
          {error}
        </div>
      )}
      {cards.map((card) => {
        const table = card.kind === "table" ? card.payload : null;
        const columns = Array.isArray(table?.columns)
          ? (table?.columns as unknown[]).map(String)
          : [];
        const rows = Array.isArray(table?.rows) ? (table?.rows as unknown[][]) : [];
        return (
          <article
            key={card.id}
            className="cv-card p-3.5 space-y-2 border-[var(--cv-rule-strong)]"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <h3 className="text-[13px] font-semibold text-[var(--cv-ink)] break-words">
                  {safeText(card.title, privacy)}
                </h3>
                <div className="text-[11px] text-[var(--cv-ink-muted)] flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                  <span className="inline-flex items-center gap-1 font-semibold">
                    <Info className="w-3 h-3" aria-hidden="true" />
                    {card.extension_name}
                  </span>
                  {card.source_name && <span>· {card.source_name}</span>}
                  {(card.as_of || card.created_at) && (
                    <span>· {formatIstDate(card.as_of || card.created_at)}</span>
                  )}
                </div>
              </div>
              <button
                type="button"
                aria-label={`Dismiss ${card.title}`}
                title="Dismiss"
                disabled={busyId === card.id}
                onClick={() => void dismiss(card.id)}
                className="w-8 h-8 shrink-0 inline-flex items-center justify-center rounded-[2px] text-[var(--cv-ink-muted)] hover:text-[var(--cv-ink)] hover:bg-[var(--cv-surface-sunken)] disabled:opacity-50"
              >
                <X className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            </div>
            {card.body && (
              <p className="text-[12.5px] leading-relaxed text-[var(--cv-ink)] whitespace-pre-line break-words">
                {safeText(card.body, privacy)}
              </p>
            )}
            {card.kind === "table" && columns.length > 0 && (
              <div className="overflow-x-auto border border-[var(--cv-rule)] rounded-[2px]" tabIndex={0}>
                <table className="cv-ledger-table cv-ledger-table-compact text-[12px]">
                  <thead>
                    <tr>
                      {columns.map((c, i) => (
                        <th key={i}>{c}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r, i) => (
                      <tr key={i}>
                        {(Array.isArray(r) ? r : [r]).map((cell, j) => (
                          <td key={j} className="break-words">
                            {safeText(String(cell ?? ""), privacy)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <div className="flex flex-wrap items-center gap-3 text-[12px]">
              {card.link_receipt_id && card.review_id && (
                <button
                  type="button"
                  onClick={() => openReview(card.review_id)}
                  className="inline-flex items-center gap-1 text-[var(--cv-accent)] font-semibold hover:underline"
                >
                  <span>Open in To review</span>
                  <span aria-hidden="true">→</span>
                </button>
              )}
              {card.source_url && (
                <a
                  href={card.source_url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex items-center gap-1 text-[var(--cv-accent)] hover:underline"
                >
                  <span>Source</span>
                  <ExternalLink className="w-3 h-3" aria-hidden="true" />
                </a>
              )}
            </div>
          </article>
        );
      })}
    </section>
  );
};
