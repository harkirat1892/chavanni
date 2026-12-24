import { describe, expect, it } from "vitest";
import {
  formatAccountKind,
  formatEventType,
  formatIndianUnits,
  formatInstrumentKind,
  formatTaxRuleRef,
} from "./format";
import { overviewPalette } from "./overview";

describe("format helpers", () => {
  it("formats unit quantities with Indian comma grouping", () => {
    expect(formatIndianUnits(123456.789, { minDecimals: 3, maxDecimals: 3 })).toBe("1,23,456.789");
    expect(formatIndianUnits("209600", { minDecimals: 0, maxDecimals: 4 })).toBe("2,09,600");
    expect(formatIndianUnits(-12500.5, { minDecimals: 2, maxDecimals: 2 })).toBe("−12,500.50");
    expect(formatIndianUnits(null)).toBe("—");
  });

  it("humanizes account kinds, instrument kinds, event types, and tax rule anchors", () => {
    expect(formatAccountKind("mf_folio")).toBe("Mutual fund folio");
    expect(formatAccountKind("fixed_income")).toBe("Fixed deposit / savings");
    expect(formatInstrumentKind("mutual_fund")).toBe("Mutual fund");
    expect(formatInstrumentKind("sgb")).toBe("Sovereign Gold Bond");
    expect(formatEventType("OPENING_LOT")).toBe("Opening balance");
    expect(formatEventType("DIVIDEND_REINVEST")).toBe("Dividend reinvestment");
    expect(formatTaxRuleRef("docs/tax-rules.md#holding-periods")).toBe(
      "Tax rules: Holding periods"
    );
  });

  it("provides more than 6 distinct chart palette colors for Asset Mix", () => {
    const palette = overviewPalette();
    expect(palette.length).toBeGreaterThanOrEqual(10);
    expect(new Set(palette).size).toBe(palette.length);
  });
});
