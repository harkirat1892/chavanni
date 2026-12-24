import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CommandPalette } from "./CommandPalette";

describe("CommandPalette", () => {
  const renderPalette = (onNavigate = vi.fn()) => {
    render(
      <CommandPalette
        open
        onClose={vi.fn()}
        shortcutsOpen={false}
        onCloseShortcuts={vi.fn()}
        pans={[]}
        selectedPan=""
        privacy={false}
        themeMode="light"
        holdings={[]}
        onNavigate={onNavigate}
        onSelectPan={vi.fn()}
        onOpenManual={vi.fn()}
        onSyncAll={vi.fn()}
        onTogglePrivacy={vi.fn()}
        onCycleTheme={vi.fn()}
      />
    );
    return { input: screen.getByRole("textbox"), onNavigate };
  };

  it.each([
    ["import", "Import statements", "inbox", { inboxSubTab: "upload" }],
    ["alert", "Alerts & webhooks", "inbox", { inboxSubTab: "alerts" }],
    ["webhook", "Alerts & webhooks", "inbox", { inboxSubTab: "alerts" }],
    ["plugin", "Extensions & broker recipes", "settings", { settingsSubTab: "extensions" }],
    ["recipe", "Extensions & broker recipes", "settings", { settingsSubTab: "extensions" }],
    ["token", "Connected apps & AI", "settings", { settingsSubTab: "mcp" }],
  ])("finds %s and navigates to %s", (query, expectedLabel, expectedTab, expectedExtra) => {
    const { input, onNavigate } = renderPalette();
    fireEvent.change(input, { target: { value: query } });
    expect(screen.queryByText(/No matching commands/i)).toBeNull();
    fireEvent.click(screen.getByText(expectedLabel));
    expect(onNavigate).toHaveBeenCalledWith(expectedTab, expectedExtra);
  });
});
