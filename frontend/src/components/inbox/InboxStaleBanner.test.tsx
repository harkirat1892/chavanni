import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { InboxImportState } from "../../hooks/useInboxImport";
import { InboxStaleBanner } from "./InboxStaleBanner";

const mockImportState = {
  setError: vi.fn(),
  runningJob: null,
  setRunningJob: vi.fn(),
} as unknown as InboxImportState;

describe("InboxStaleBanner", () => {
  it("uses singular grammar and points to the Import tab when not on upload", () => {
    const setSubTab = vi.fn();
    render(
      <InboxStaleBanner
        staleChips={[
          {
            source_kind: "zerodha_tradebook",
            label: "Zerodha",
            last_date: "2026-01-01",
            age_days: 45,
            stale: true,
            last_checked_at: null,
          },
        ]}
        subTab="review"
        setSubTab={setSubTab}
        onRunJob={vi.fn()}
        s={mockImportState}
      />
    );
    expect(screen.getByText("1 source needs attention")).toBeTruthy();
    expect(screen.getByText(/on the Import tab to refresh/i)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Go to Import/i }));
    expect(setSubTab).toHaveBeenCalledWith("upload");
  });

  it("says below when already on the Import tab", () => {
    render(
      <InboxStaleBanner
        staleChips={[
          {
            source_kind: "zerodha_tradebook",
            label: "Zerodha",
            last_date: "2026-01-01",
            age_days: 45,
            stale: true,
            last_checked_at: null,
          },
          {
            source_kind: "cas_pdf",
            label: "CAS PDF",
            last_date: "2026-01-01",
            age_days: 45,
            stale: true,
            last_checked_at: null,
          },
        ]}
        subTab="upload"
        setSubTab={vi.fn()}
        onRunJob={vi.fn()}
        s={mockImportState}
      />
    );
    expect(screen.getByText("2 sources need attention")).toBeTruthy();
    expect(screen.getAllByText(/below to refresh/i).length).toBe(2);
  });
});
