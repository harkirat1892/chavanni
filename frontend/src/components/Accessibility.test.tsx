import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "./shell/AppShell";
import { CommandPalette } from "./common/CommandPalette";
import { ToggleSwitch } from "./common/ToggleSwitch";
import { SgbDetailsPanel } from "./holdings/SgbDetailsPanel";
import { AuthScreen } from "../pages/AuthScreen";

describe("Issue #283 accessibility regressions", () => {
  it("marks active navigation items with aria-current=page in AppShell", () => {
    render(
      <AppShell
        activeTab="tax"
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
        onOpenCommandPalette={vi.fn()}
        onOpenShortcuts={vi.fn()}
      >
        <h1>Tax</h1>
      </AppShell>
    );

    const currentButtons = screen
      .getAllByRole("button", { name: /Tax/i })
      .filter((btn) => btn.getAttribute("aria-current") === "page");
    expect(currentButtons.length).toBeGreaterThanOrEqual(2);
  });

  it("renders a main landmark on the signed-out AuthScreen", () => {
    render(
      <AuthScreen
        hasPasskeys={true}
        rpId="localhost"
        onAuthenticated={vi.fn()}
      />
    );
    expect(screen.getByRole("main")).toBeTruthy();
  });

  it("makes the keyboard shortcuts list focusable for keyboard scrolling", () => {
    render(
      <CommandPalette
        open={false}
        onClose={vi.fn()}
        shortcutsOpen={true}
        onCloseShortcuts={vi.fn()}
        pans={[]}
        selectedPan=""
        privacy={false}
        themeMode="system"
        holdings={[]}
        onNavigate={vi.fn()}
        onSelectPan={vi.fn()}
        onOpenManual={vi.fn()}
        onSyncAll={vi.fn()}
        onTogglePrivacy={vi.fn()}
        onCycleTheme={vi.fn()}
      />
    );
    const dialog = screen.getByRole("dialog", { name: "Keyboard shortcuts" });
    const scrollable = dialog.querySelector(".overflow-y-auto");
    expect(scrollable?.getAttribute("tabindex")).toBe("0");
  });

  it("renders SGB details heading as h3 to match RightPanel h2 hierarchy", () => {
    render(
      <SgbDetailsPanel
        details={{
          isin: "IN0020210046",
          series_name: "SGB 2021-22 Series I",
          nse_symbol: "SGBMAY29I",
          issue_date: "2021-05-25",
          maturity_date: "2029-05-25",
          face_value: "4777",
          coupon_pct: "2.5",
          from_builtin_table: true,
          has_user_details: false,
          can_edit: false,
          source_issue: null,
        }}
        privacy={false}
        onSubmit={vi.fn()}
      />
    );
    expect(screen.getByRole("heading", { level: 3, name: "SGB details" })).toBeTruthy();
  });

  it("renders ToggleSwitch track and knob classes for forced-colors visibility", () => {
    render(<ToggleSwitch checked={true} onChange={vi.fn()} label="Auto sync" />);
    const sw = screen.getByRole("switch", { name: "Auto sync" });
    expect(sw.querySelector(".cv-switch-track")).toBeTruthy();
    expect(sw.querySelector(".cv-switch-knob")).toBeTruthy();
  });
});
