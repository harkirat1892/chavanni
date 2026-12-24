import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "./AppShell";
import { RightPanel } from "./RightPanel";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("RightPanel layout and breakpoint alignment", () => {
  it("positions below --cv-top-bar and queries the 1440px dock breakpoint", () => {
    const queries: string[] = [];
    vi.spyOn(window, "matchMedia").mockImplementation((query: string) => {
      queries.push(query);
      return {
        matches: query === "(min-width: 1440px)",
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      } as unknown as MediaQueryList;
    });

    render(
      <RightPanel open title="Parag Parikh Flexi Cap" onClose={vi.fn()}>
        <div>Body</div>
      </RightPanel>
    );

    expect(queries).toContain("(min-width: 1440px)");
    const panel = screen.getByRole("complementary", { name: "Parag Parikh Flexi Cap" });
    expect(panel.className).toContain("top-[var(--cv-top-bar,52px)]");
    expect(panel.className).toContain("min-[1440px]:top-[var(--cv-top-bar,52px)]");
    expect(panel.className).toContain("min-[1440px]:h-[calc(100vh-var(--cv-top-bar,52px))]");
  });
});

describe("AppShell sample mode bar", () => {
  it("asks for confirmation before leaving sample mode", async () => {
    const user = userEvent.setup();
    const onLeaveSample = vi.fn();
    render(
      <AppShell
        activeTab="holdings"
        onSelectTab={vi.fn()}
        pans={[]}
        selectedPan=""
        onSelectPan={vi.fn()}
        selectedBucket="all"
        onSelectBucket={vi.fn()}
        privacy={false}
        onTogglePrivacy={vi.fn()}
        themeMode="system"
        onCycleTheme={vi.fn()}
        onLogout={vi.fn()}
        sampleMode
        onLeaveSample={onLeaveSample}
        onOpenCommandPalette={vi.fn()}
        onOpenShortcuts={vi.fn()}
      >
        <div>Holdings content</div>
      </AppShell>
    );

    await user.click(screen.getByRole("button", { name: "Leave" }));
    expect(onLeaveSample).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onLeaveSample).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Leave" }));
    await user.click(screen.getByRole("button", { name: "Confirm leave" }));
    expect(onLeaveSample).toHaveBeenCalledTimes(1);
  });
});
