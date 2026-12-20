import React, { useEffect, useState } from "react";
import { InboxHistoryTab } from "../components/inbox/InboxHistoryTab";
import { InboxJobsTab } from "../components/inbox/InboxJobsTab";
import { InboxReviewTab } from "../components/inbox/InboxReviewTab";
import { InboxStaleBanner } from "../components/inbox/InboxStaleBanner";
import { InboxUploadTab } from "../components/inbox/InboxUploadTab";
import { useInboxImport } from "../hooks/useInboxImport";
import type { InboxPageProps, InboxSubTab } from "../lib/inbox";

export type { InboxSubTab } from "../lib/inbox";

export const InboxPage: React.FC<InboxPageProps> = ({
  imports,
  jobs,
  pans,
  accounts,
  scheduledJobs = [],
  staleChips = [],
  activeSubTab,
  focusJob = null,
  onChangeSubTab,
  privacy,
  sampleMode = false,
  onNavigateSettings,
  reviewItems = [],
  reviewFocusId = null,
  reviewPendingCount = 0,
  onPreview,
  onReviewPreview,
  onRefreshInbox,
  onRereadImport,
  onCommit,
  onBatchComplete,
  onReverseImport,
  onRunJob,
}) => {
  const s = useInboxImport({
    onPreview,
    onRereadImport,
    onCommit,
    onBatchComplete,
    onReviewPreview,
    pans,
  });
  const [localSubTab, setLocalSubTab] = useState<InboxSubTab>("upload");
  const subTab = activeSubTab ?? localSubTab;
  const setSubTab = (next: InboxSubTab) => {
    setLocalSubTab(next);
    onChangeSubTab?.(next);
  };

  // Open To review by default when something is waiting, unless the owner picked Upload.
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (activeSubTab || touched) return;
    if (reviewPendingCount > 0) setLocalSubTab("review");
  }, [activeSubTab, touched, reviewPendingCount]);

  const pick = (next: InboxSubTab) => {
    setTouched(true);
    s.setError(null);
    setSubTab(next);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-[20px] font-semibold tracking-tight">Inbox</h1>
        <div className="flex flex-wrap items-center gap-1 border border-[var(--cv-rule)] rounded-[2px] bg-[var(--cv-surface-raised)] p-1 shadow-[var(--cv-shadow-card)]">
          {(
            [
              ["review", `To review${reviewPendingCount > 0 ? ` (${reviewPendingCount})` : ""}`],
              ["upload", "Upload"],
              ["history", `History (${imports.length})`],
              ["jobs", "Jobs"],
            ] as const
          ).map(([id, lbl]) => (
            <button
              key={id}
              type="button"
              onClick={() => pick(id)}
              className={`px-3 py-1 rounded-[2px] text-[13px] transition-colors ${
                subTab === id
                  ? "bg-[var(--cv-accent)] text-[var(--cv-accent-ink)] font-semibold"
                  : "text-[var(--cv-ink-muted)] hover:text-[var(--cv-ink)]"
              }`}
            >
              {lbl}
            </button>
          ))}
        </div>
      </div>

      <InboxStaleBanner
        staleChips={staleChips}
        subTab={subTab}
        setSubTab={pick}
        onRunJob={onRunJob}
        s={s}
        sampleMode={sampleMode}
      />

      {subTab === "review" && (
        <InboxReviewTab
          s={s}
          items={reviewItems}
          pans={pans}
          accounts={accounts}
          privacy={privacy}
          focusId={reviewFocusId}
          onRefresh={onRefreshInbox || (async () => {})}
          onOpenUpload={() => pick("upload")}
        />
      )}

      {subTab === "upload" && (
        <InboxUploadTab s={s} pans={pans} accounts={accounts} privacy={privacy} />
      )}

      {subTab === "history" && (
        <InboxHistoryTab
          s={s}
          imports={imports}
          onReverseImport={onReverseImport}
          onShowUpload={() => pick("upload")}
          onChanged={onRefreshInbox}
        />
      )}

      {subTab === "jobs" && (
        <InboxJobsTab
          s={s}
          jobs={jobs}
          scheduledJobs={scheduledJobs}
          sampleMode={sampleMode}
          focusJob={focusJob}
          onNavigateSettings={onNavigateSettings}
          onRunJob={onRunJob}
        />
      )}
    </div>
  );
};
