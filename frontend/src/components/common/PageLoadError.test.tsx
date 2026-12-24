import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { lazyWithRetry } from "../../lib/lazyRetry";
import { PageLoadErrorBoundary } from "./PageLoadError";

function Broken(): React.ReactNode {
  throw new Error("Failed to fetch dynamically imported module");
}

describe("PageLoadErrorBoundary", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows a panel load error inside the slide-over panel with a close button", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <PageLoadErrorBoundary resetKey="panel-1" panel={{ title: "Holding details", onClose }}>
        <Broken />
      </PageLoadErrorBoundary>
    );
    const panel = screen.getByRole("complementary", { name: "Holding details" });
    expect(panel.contains(screen.getByRole("alert"))).toBe(true);
    expect(screen.getByRole("button", { name: "Reload page" })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Close panel" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("shows a page load error inline when no panel is configured", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <PageLoadErrorBoundary resetKey="overview">
        <Broken />
      </PageLoadErrorBoundary>
    );
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getByText("This page could not be loaded")).toBeTruthy();
  });

  it("shows 'Chavanni can't be reached' when the server is down and recovers on Try again", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      })
    );
    let attempts = 0;
    const RecoverablePage = lazyWithRetry(async () => {
      attempts += 1;
      if (attempts === 1) {
        throw new TypeError("Failed to fetch dynamically imported module");
      }
      return { default: () => <div>Recovered page content</div> };
    });

    render(
      <PageLoadErrorBoundary resetKey="tax">
        <React.Suspense fallback={<div>Loading…</div>}>
          <RecoverablePage />
        </React.Suspense>
      </PageLoadErrorBoundary>
    );

    await waitFor(() => {
      expect(screen.getByText("Chavanni can't be reached")).toBeTruthy();
    });
    expect(screen.queryByText(/An update may have replaced/)).toBeNull();

    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(screen.getByText("Recovered page content")).toBeTruthy();
    });
    expect(attempts).toBe(2);
    vi.unstubAllGlobals();
  });
});
