import { ChevronDown, ChevronUp } from "lucide-react";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiJson } from "../../lib/api";
import { NpsAccountForm } from "./NpsAccountForm";
import { NpsChargeForm } from "./NpsChargeForm";
import { NpsContributionForm } from "./NpsContributionForm";
import { NpsNavForm } from "./NpsNavForm";
import { NpsSchemeChangeForm } from "./NpsSchemeChangeForm";
import { NpsSummary } from "./NpsSummary";
import type { MetaResponse, NpsSummaryResponse } from "./npsShared";

export interface NpsPanelProps {
  privacy: boolean;
  selectedPan?: string;
  onChanged?: () => Promise<void> | void;
}

type FormTab = "account" | "contribution" | "change" | "charge" | "nav";

const NpsPanel: React.FC<NpsPanelProps> = ({ privacy, selectedPan, onChanged }) => {
  const [open, setOpen] = useState(false);
  const [formTab, setFormTab] = useState<FormTab>("account");
  const [meta, setMeta] = useState<MetaResponse | null>(null);
  const [summary, setSummary] = useState<{ pan: string; data: NpsSummaryResponse } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [feedBusy, setFeedBusy] = useState(false);
  const requestSeq = useRef(0);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      const seq = ++requestSeq.current;
      const pan = selectedPan ?? "";
      try {
        const qs = pan ? `?pan_id=${encodeURIComponent(pan)}` : "";
        const [m, s] = await Promise.all([
          apiJson<MetaResponse>("/api/meta", signal ? { signal } : undefined),
          apiJson<NpsSummaryResponse>(`/api/nps/summary${qs}`, signal ? { signal } : undefined),
        ]);
        if (signal?.aborted || seq !== requestSeq.current) return;
        setMeta(m);
        setSummary({ pan, data: s });
        setError(null);
      } catch (err) {
        if (signal?.aborted || seq !== requestSeq.current) return;
        if ((err as { name?: string } | null)?.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Could not load NPS data");
      }
    },
    [selectedPan]
  );

  useEffect(() => {
    const controller = new AbortController();
    setError(null);
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const pans = meta?.pans ?? [];
  const currentSummary =
    summary && summary.pan === (selectedPan ?? "") ? summary.data : null;
  const accounts = currentSummary?.accounts ?? [];
  const holdings = currentSummary?.holdings ?? [];
  const events = currentSummary?.events ?? [];
  const fallbackPan = useCallback(
    (m: MetaResponse | null) => {
      if (!m) return "";
      const selected = selectedPan
        ? m.pans.find((p) => p.pan_id === selectedPan)
        : m.pans.find((p) => p.is_primary) || m.pans[0];
      return selected?.pan || "";
    },
    [selectedPan]
  );

  const refresh = async () => {
    await onChanged?.();
    await load();
  };
  const onSaved = async (message: string) => {
    setError(null);
    setNotice(message);
    await refresh();
  };
  const onError = (message: string) => {
    setNotice(null);
    setError(message);
  };

  const toggleFeed = async (next: boolean) => {
    setFeedBusy(true);
    try {
      await apiJson("/api/nps/nav-feed", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: next }),
      });
      setError(null);
      setNotice(
        next
          ? "Automatic NPS NAV download is on. Chavanni will fetch the public daily file from Protean eGov."
          : "Automatic NPS NAV download is off."
      );
      await refresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Could not change the NPS NAV feed");
    } finally {
      setFeedBusy(false);
    }
  };

  return (
    <section className="cv-card p-3.5 sm:p-4 space-y-3" aria-label="NPS holdings">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-[14px] font-semibold flex items-center gap-2">
            NPS (National Pension System)
            <span className="px-1.5 py-0.5 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface-sunken)] text-[10px] font-semibold text-[var(--cv-ink-muted)]">
              {holdings.length} scheme{holdings.length === 1 ? "" : "s"}
            </span>
          </h2>
        </div>
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface-raised)] text-[12px] font-semibold hover:border-[var(--cv-accent)]"
          aria-expanded={open}
        >
          {open ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          <span>Add or manage NPS</span>
        </button>
      </div>

      <NpsSummary
        accounts={accounts}
        holdings={holdings}
        events={events}
        privacy={privacy}
        taxNote={currentSummary?.tax_note || "NPS tax isn't supported yet"}
        feedEnabled={!!currentSummary?.nav_feed_enabled}
        feedBusy={feedBusy}
        onToggleFeed={toggleFeed}
      />

      {open && (
        <div className="space-y-3 border-t border-[var(--cv-rule)] pt-3">
          <div
            role="group"
            aria-label="NPS actions"
            className="flex flex-wrap items-center gap-1 border border-[var(--cv-rule)] rounded-[2px] bg-[var(--cv-surface-raised)] p-1 text-[12px] w-fit"
          >
            {(
              [
                ["account", "Add account"],
                ["contribution", "Contribution"],
                ["change", "Scheme change"],
                ["charge", "Charge"],
                ["nav", "Enter NAV"],
              ] as const
            ).map(([id, text]) => (
              <button
                key={id}
                type="button"
                aria-pressed={formTab === id}
                aria-current={formTab === id ? "true" : undefined}
                onClick={() => setFormTab(id)}
                className={`px-2.5 py-1 rounded-[2px] ${
                  formTab === id
                    ? "bg-[var(--cv-accent)] text-[var(--cv-accent-ink)] font-semibold"
                    : "text-[var(--cv-ink-muted)] hover:text-[var(--cv-ink)]"
                }`}
              >
                {text}
              </button>
            ))}
          </div>
          {error && (
            <div
              role="alert"
              className="p-2 rounded-[2px] border border-[var(--cv-error)] bg-[var(--cv-error-soft)] text-[var(--cv-error)] text-[12px]"
            >
              {error}
            </div>
          )}
          {notice && (
            <div className="p-2 rounded-[2px] border border-[var(--cv-gain)]/50 bg-[var(--cv-gain-soft)] text-[12px]">
              {notice}
            </div>
          )}
          {formTab === "account" && (
            <NpsAccountForm
              key={fallbackPan(meta)}
              pans={pans}
              initialPan={fallbackPan(meta)}
              onSaved={onSaved}
              onError={onError}
            />
          )}
          {formTab === "contribution" && (
            <NpsContributionForm accounts={accounts} onSaved={onSaved} onError={onError} />
          )}
          {formTab === "change" && (
            <NpsSchemeChangeForm
              accounts={accounts}
              holdings={holdings}
              onSaved={onSaved}
              onError={onError}
            />
          )}
          {formTab === "charge" && (
            <NpsChargeForm
              accounts={accounts}
              holdings={holdings}
              onSaved={onSaved}
              onError={onError}
            />
          )}
          {formTab === "nav" && (
            <NpsNavForm holdings={holdings} onSaved={onSaved} onError={onError} />
          )}
        </div>
      )}
    </section>
  );
};

export default NpsPanel;
