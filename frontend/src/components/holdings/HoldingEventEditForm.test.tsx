import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { HoldingEventEditForm } from "./HoldingEventEditForm";

type HoldingDetailResponse = components["schemas"]["HoldingDetailResponse"];
type EventFormValues = Parameters<typeof HoldingEventEditForm>[0]["evDraft"];

const baseEvent = {
  id: 5,
  event_type: "BUY",
  trade_date: "2026-4-10",
  quantity: "10",
  price: "100",
  amount: "1000",
  fees: "0",
  instrument_name: "Made Up Ltd",
};

function detailWithPrice(price: string): HoldingDetailResponse {
  return {
    holding: { kind: "equity" },
    events: [{ ...baseEvent, price, amount: String(10 * Number(price)) }],
  } as unknown as HoldingDetailResponse;
}

describe("HoldingEventEditForm retry after a refresh", () => {
  it("sends the same change payload again when the refreshed row already shows it", async () => {
    const onEditEvent = vi
      .fn()
      .mockRejectedValueOnce(new Error("Chavanni can't be reached."))
      .mockResolvedValueOnce(undefined);
    const draft: EventFormValues = {
      event_type: "BUY",
      trade_date: "2026-4-10",
      quantity: "10",
      price: "105",
      amount: "1050",
      fees: "0",
      employee_amount: "",
      employer_amount: "",
      voluntary_amount: "",
      taxable_corpus: "",
    };
    const props = {
      detail: detailWithPrice("100"),
      editingEvId: 5 as number | null,
      evDraft: draft,
      setEvDraft: vi.fn(),
      mutBusy: false,
      setMutBusy: vi.fn(),
      setMutErr: vi.fn(),
      editShortfall: null,
      setEditShortfall: vi.fn(),
      onEditEvent,
      setEditingEvId: vi.fn(),
    };
    const view = render(<HoldingEventEditForm {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(onEditEvent).toHaveBeenCalledTimes(1));
    // A data refresh puts the already-saved value on the row while the form stays open.
    view.rerender(<HoldingEventEditForm {...props} detail={detailWithPrice("105")} />);
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(onEditEvent).toHaveBeenCalledTimes(2));
    const first = onEditEvent.mock.calls[0][1] as Record<string, unknown>;
    const second = onEditEvent.mock.calls[1][1] as Record<string, unknown>;
    expect(second.price).toBe("105");
    expect(second.amount).toBe("1050");
    expect(second.save_key).toBe(first.save_key);
  });
});

describe("HoldingEventEditForm per-kind field visibility and hints", () => {
  function renderFor(kind: string, evOverrides: Record<string, unknown>, draftOverrides: Partial<EventFormValues> = {}) {
    const ev = {
      ...baseEvent,
      ...evOverrides,
    };
    const draft: EventFormValues = {
      event_type: String(ev.event_type),
      trade_date: String(ev.trade_date),
      quantity: String(ev.quantity),
      price: String(ev.price),
      amount: String(ev.amount),
      fees: String(ev.fees),
      employee_amount: String((ev as Record<string, unknown>).employee_amount ?? ""),
      employer_amount: String((ev as Record<string, unknown>).employer_amount ?? ""),
      voluntary_amount: String((ev as Record<string, unknown>).voluntary_amount ?? ""),
      taxable_corpus: String((ev as Record<string, unknown>).taxable_corpus ?? ""),
      ...draftOverrides,
    };
    const onEditEvent = vi.fn().mockResolvedValue(undefined);
    const view = render(
      <HoldingEventEditForm
        detail={{ holding: { kind }, events: [ev] } as unknown as HoldingDetailResponse}
        editingEvId={5}
        evDraft={draft}
        setEvDraft={vi.fn()}
        mutBusy={false}
        setMutBusy={vi.fn()}
        setMutErr={vi.fn()}
        editShortfall={null}
        setEditShortfall={vi.fn()}
        onEditEvent={onEditEvent}
        setEditingEvId={vi.fn()}
      />
    );
    return { onEditEvent, unmount: view.unmount };
  }

  it("hides Units, Price, and Fees for EPF CONTRIBUTION and shows no synthetic price hint", () => {
    renderFor(
      "epf",
      { event_type: "CONTRIBUTION", quantity: "1", price: "1", amount: "10000" },
      { amount: "12000" }
    );
    expect(screen.queryByLabelText("Quantity")).toBeNull();
    expect(screen.queryByLabelText("Units")).toBeNull();
    expect(screen.queryByLabelText("Price")).toBeNull();
    expect(screen.queryByLabelText("Fees")).toBeNull();
    expect(screen.getByLabelText("Contribution amount (₹)")).toBeTruthy();
    expect(screen.getByLabelText("Employee amount (₹)")).toBeTruthy();
    expect(screen.getByLabelText("Employer amount (₹)")).toBeTruthy();
    expect(screen.queryByText(/Price will become/i)).toBeNull();
    const options = Array.from(screen.getByLabelText("Event type").querySelectorAll("option")).map(
      (o) => o.textContent
    );
    expect(options).toEqual(["CONTRIBUTION", "INTEREST", "VALUATION", "OPENING_LOT", "WITHDRAWAL"]);
  });

  it("hides Units, Price, and Fees for equity DIVIDEND and SGB INTEREST", () => {
    const { unmount } = renderFor(
      "equity",
      { event_type: "DIVIDEND", quantity: "1", price: "1", amount: "500" },
      { amount: "650" }
    );
    expect(screen.queryByLabelText("Quantity")).toBeNull();
    expect(screen.queryByLabelText("Price")).toBeNull();
    expect(screen.queryByLabelText("Fees")).toBeNull();
    expect(screen.getByLabelText("Dividend amount (₹)")).toBeTruthy();
    expect(screen.queryByText(/Price will become/i)).toBeNull();
    unmount();

    renderFor(
      "sgb",
      { event_type: "INTEREST", quantity: "1", price: "1", amount: "1250" },
      { amount: "1300" }
    );
    expect(screen.queryByLabelText("Quantity")).toBeNull();
    expect(screen.queryByLabelText("Price")).toBeNull();
    expect(screen.queryByLabelText("Fees")).toBeNull();
    expect(screen.getByLabelText("Interest amount (₹)")).toBeTruthy();
    expect(screen.queryByText(/Price will become/i)).toBeNull();
  });

  it("shows Units and Stated value for custom VALUATION and hides Price and Fees", () => {
    renderFor(
      "custom",
      { event_type: "VALUATION", quantity: "2", price: "5000", amount: "10000" },
      { amount: "12000" }
    );
    expect(screen.getByLabelText("Units")).toBeTruthy();
    expect(screen.getByLabelText("Stated value (₹)")).toBeTruthy();
    expect(screen.queryByLabelText("Price")).toBeNull();
    expect(screen.queryByLabelText("Fees")).toBeNull();
    expect(screen.queryByText(/Price will become/i)).toBeNull();
  });

  it("shows employee, employer, and voluntary split fields for NPS BUY and submits voluntary_amount", async () => {
    const { onEditEvent } = renderFor(
      "nps",
      { event_type: "BUY", quantity: "10", price: "50", amount: "500" },
      { employee_amount: "200", employer_amount: "200", voluntary_amount: "100" }
    );
    expect(screen.getByLabelText("Quantity")).toBeTruthy();
    expect(screen.getByLabelText("Price")).toBeTruthy();
    expect(screen.getByLabelText("Fees")).toBeTruthy();
    expect(screen.getByLabelText("Employee share (₹)")).toBeTruthy();
    expect(screen.getByLabelText("Employer share (₹)")).toBeTruthy();
    expect(screen.getByLabelText("Voluntary share (₹)")).toBeTruthy();
    const options = Array.from(screen.getByLabelText("Event type").querySelectorAll("option")).map(
      (o) => o.textContent
    );
    expect(options).toEqual(["BUY"]);
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(onEditEvent).toHaveBeenCalledTimes(1));
    const payload = onEditEvent.mock.calls[0][1] as Record<string, unknown>;
    expect(payload.employee_amount).toBe("200");
    expect(payload.employer_amount).toBe("200");
    expect(payload.voluntary_amount).toBe("100");
  });
});
