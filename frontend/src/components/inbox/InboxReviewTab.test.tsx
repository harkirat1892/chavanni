import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { InboxImportState } from "../../hooks/useInboxImport";
import type { ReviewItemDto } from "../../lib/extensions";
import { InboxReviewTab } from "./InboxReviewTab";

const Y = "2026";
const day = (d: string) => [Y, "12", d].join("-");

const s = {
  batchItems: [],
  previewing: false,
  error: null,
  setError: vi.fn(),
  clearAllFiles: vi.fn(),
  startReviewPreview: vi.fn(),
} as unknown as InboxImportState;

const baseItem: ReviewItemDto = {
  id: 1,
  kind: "statement",
  status: "needs_review",
  origin: "extension",
  extension_id: "mail-fetcher",
  extension_name: "Mail fetcher",
  extension_revoked: false,
  receipt_id: "rcpt_1",
  filename: "CAS.pdf",
  sha256: "abc",
  source_kind: "cas_pdf",
  summary: {
    parse_status: "needs_review",
    new_count: 12,
    duplicate_count: 0,
    conflict_count: 1,
    question_count: 2,
    clean: false,
  },
  created_at: `${day("10")}T06:00:00+00:00`,
  updated_at: `${day("10")}T06:00:00+00:00`,
  decided_at: null,
  change: null,
};

const changeItem: ReviewItemDto = {
  ...baseItem,
  id: 2,
  kind: "change_set",
  extension_id: "corp-action-proposer",
  extension_name: "Corporate actions",
  filename: null,
  summary: { parse_status: "ready", requires_choice: true },
  change: {
    change_set_id: 4,
    status: "needs_review",
    operations: [
      {
        kind: "corporate_action",
        instrument_id: 9,
        action_kind: "$choice",
        ex_date: day("10"),
        ratio_num: "2",
        ratio_den: "1",
      },
    ],
    evidence: {
      source_name: "bhavcopy",
      quotes: [
        { document: "bhavcopy rows", text: `${day("10")} ALPHA close 50`, verified: true },
        { document: "bhavcopy rows", text: "made up quote", verified: false },
      ],
      producers: [{ id: "corp-action-proposer", version: "0.1.0", name: "Corporate actions" }],
    },
    owner_choice: {
      id: "action_kind",
      prompt: "Is this a split or a bonus?",
      options: [
        { value: "SPLIT", label: "Split" },
        { value: "BONUS", label: "Bonus" },
      ],
    },
    owner_choice_value: null,
    requires_choice: true,
    stale: false,
    preview: { accounts: [], warnings: [], evidence_quotes: [] },
    preview_generation: "",
    preview_revision: "rev-1",
    applied_ids: {},
  },
};

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("InboxReviewTab", () => {
  it("lists statements with their counts and opens the existing preview", () => {
    const state = {
      ...s,
      startReviewPreview: vi.fn().mockResolvedValue({}),
    } as unknown as InboxImportState;
    render(
      <InboxReviewTab
        s={state}
        items={[baseItem]}
        pans={[]}
        accounts={[]}
        privacy={false}
        onRefresh={vi.fn()}
      />
    );
    expect(screen.getByText("CAS.pdf")).toBeTruthy();
    expect(screen.getByText(/12 new rows/)).toBeTruthy();
    expect(screen.getByText(/1 conflict/)).toBeTruthy();
    expect(screen.getByText(/2 questions/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open preview" }));
    expect(state.startReviewPreview).toHaveBeenCalledWith(1, "");
  });

  it("shows change evidence verification, owner choice and disables approval until chosen", async () => {
    const fetchMock = vi.fn(async () => {
      return new Response(JSON.stringify({ ...changeItem, change: { ...changeItem.change, requires_choice: false } }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const onRefresh = vi.fn();
    render(
      <InboxReviewTab
        s={s}
        items={[changeItem]}
        pans={[]}
        accounts={[]}
        privacy={false}
        focusId={2}
        onRefresh={onRefresh}
      />
    );
    expect(screen.getByText("Verified")).toBeTruthy();
    expect(screen.getByText("Unverified — not in source")).toBeTruthy();
    expect(screen.getByText("Is this a split or a bonus?")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Approve & apply/ })).toBeNull();
    fireEvent.change(screen.getByLabelText("Is this a split or a bonus?"), {
      target: { value: "SPLIT" },
    });
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/inbox/review/2/refresh",
        expect.objectContaining({ method: "POST" })
      )
    );
    await waitFor(() => expect(onRefresh).toHaveBeenCalled());
  });

  it("reverts a failed owner-choice refresh so the old preview cannot be applied blindly", async () => {
    const chosen: ReviewItemDto = {
      ...changeItem,
      change: {
        ...changeItem.change!,
        requires_choice: false,
        owner_choice_value: "SPLIT",
        preview: { accounts: [], warnings: [], evidence_quotes: [] },
      },
    };
    const fetchMock = vi.fn(async () => {
      return new Response(JSON.stringify({ detail: "ledger changed" }), {
        status: 400,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(
      <InboxReviewTab
        s={s}
        items={[chosen]}
        pans={[]}
        accounts={[]}
        privacy={false}
        onRefresh={vi.fn()}
      />
    );
    const select = screen.getByLabelText("Is this a split or a bonus?") as HTMLSelectElement;
    expect(select.value).toBe("SPLIT");
    expect(
      (screen.getByRole("button", { name: /Approve & apply/ }) as HTMLButtonElement).disabled
    ).toBe(false);
    fireEvent.change(select, { target: { value: "BONUS" } });
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByText(/ledger changed/)).toBeTruthy());
    expect(select.value).toBe("SPLIT");
    expect(
      (screen.getByRole("button", { name: /Approve & apply/ }) as HTMLButtonElement).disabled
    ).toBe(false);
  });

  it("shows the hand-entry warning and monotonic units before and after", () => {
    const ready: ReviewItemDto = {
      ...changeItem,
      change: {
        ...changeItem.change!,
        requires_choice: false,
        owner_choice: null,
        preview: {
          accounts: [
            {
              account_id: 3,
              account_label: "Broker · A1",
              instrument_id: 9,
              instrument_name: "Manual Alpha",
              isin: "INE000A01012",
              units_before: "5",
              units_after: "10",
              cost_before: "500",
              cost_after: "500",
            },
          ],
          warnings: [
            {
              account_id: 3,
              instrument_id: 9,
              message: "Entered by hand: check whether this quantity already includes the change.",
            },
          ],
          evidence_quotes: [],
        },
      },
    };
    render(
      <InboxReviewTab
        s={s}
        items={[ready]}
        pans={[]}
        accounts={[]}
        privacy={false}
        onRefresh={vi.fn()}
      />
    );
    expect(screen.getByText(/Entered by hand: check whether this quantity already includes the change/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Approve & apply/ })).toBeTruthy();
    expect(screen.getByText("Manual Alpha")).toBeTruthy();
    expect(screen.getByText("10")).toBeTruthy();
  });

  it("asks for a statement password when the preview needs one", () => {
    const passwordItem: ReviewItemDto = {
      ...baseItem,
      summary: { parse_status: "needs_password", error: "Password required" },
    };
    render(
      <InboxReviewTab
        s={s}
        items={[passwordItem]}
        pans={[]}
        accounts={[]}
        privacy={false}
        onRefresh={vi.fn()}
      />
    );
    expect(screen.getByText(/Needs the statement password/)).toBeTruthy();
    expect(screen.getByLabelText("Statement password")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Unlock preview" })).toBeTruthy();
  });
});
