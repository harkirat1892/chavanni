import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OpenInboxReviewContext } from "../../lib/extensions";
import { ExtensionCards } from "./ExtensionCards";

afterEach(() => {
  vi.unstubAllGlobals();
});

const Y = "2026";
const day = (d: string) => [Y, "12", d].join("-");

describe("ExtensionCards", () => {
  it("renders a card with source, table, review link and dismiss", async () => {
    const calls: Array<{ url: string; method: string }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url, method: init?.method || "GET" });
        if ((init?.method || "GET") === "GET") {
          return new Response(
            JSON.stringify([
              {
                id: 4,
                extension_id: "notes",
                receipt_id: "r1",
                kind: "table",
                title: "Split watch",
                body: "Prices halved overnight.",
                payload: { columns: ["Day", "Close"], rows: [[day("09"), "100"], [day("10"), "50"]] },
                attach_type: "holding",
                attach_id: "9",
                source_url: "https://example.test/filing",
                source_name: "Bhavcopy",
                as_of: day("10"),
                expires_at: null,
                link_receipt_id: "r1",
                created_at: `${day("10")}T06:00:00+00:00`,
                dismissed_at: null,
                extension_name: "Notes",
                review_id: 12,
              },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify({ dismissed: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      })
    );
    const openReview = vi.fn();
    render(
      <OpenInboxReviewContext.Provider value={openReview}>
        <ExtensionCards attachType="holding" attachId={9} />
      </OpenInboxReviewContext.Provider>
    );
    expect(await screen.findByText("Split watch")).toBeTruthy();
    expect(screen.getByText("Notes")).toBeTruthy();
    expect(screen.getByText(/Bhavcopy/)).toBeTruthy();
    expect(screen.getAllByText(new RegExp(day("10"))).length).toBeGreaterThan(0);
    expect(screen.getByText("Close")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Open in To review/ }));
    expect(openReview).toHaveBeenCalledWith(12);
    fireEvent.click(screen.getByRole("button", { name: "Dismiss Split watch" }));
    await waitFor(() => expect(screen.queryByText("Split watch")).toBeNull());
    expect(calls.some((c) => c.url === "/api/extension-cards/4/dismiss" && c.method === "POST")).toBe(true);
  });
});
