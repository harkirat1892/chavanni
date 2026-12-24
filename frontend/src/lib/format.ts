/** Shared human-readable number and code formatters for the UI. */

const UPPER_TOKENS = new Set([
  "stcg",
  "ltcg",
  "sgb",
  "epf",
  "ppf",
  "nps",
  "fd",
  "etf",
  "mf",
  "fmv",
  "stt",
  "itr",
  "pan",
  "rsu",
  "espp",
  "111a",
  "112a",
  "50aa",
  "115bbda",
]);

function humanizeSlug(raw: string): string {
  return raw
    .replace(/-/g, "_")
    .split("_")
    .filter(Boolean)
    .map((word, idx) => {
      const low = word.toLowerCase();
      if (UPPER_TOKENS.has(low)) return word.toUpperCase();
      return idx === 0 ? low.charAt(0).toUpperCase() + low.slice(1) : low;
    })
    .join(" ");
}

/**
 * Format unit/share quantities with Indian comma grouping (en-IN), matching Positions.
 */
export function formatIndianUnits(
  value: string | number | null | undefined,
  options: { minDecimals?: number; maxDecimals?: number } = {}
): string {
  if (value === null || value === undefined || value === "") return "—";
  const num = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(num)) return String(value);
  const minDecimals = options.minDecimals ?? 0;
  const maxDecimals = options.maxDecimals ?? Math.max(minDecimals, 4);
  const sign = num < 0 ? "−" : "";
  return (
    sign +
    Math.abs(num).toLocaleString("en-IN", {
      minimumFractionDigits: minDecimals,
      maximumFractionDigits: maxDecimals,
    })
  );
}

const ACCOUNT_KIND_LABELS: Record<string, string> = {
  demat: "Demat",
  mf_folio: "Mutual fund folio",
  broker: "Broker",
  fixed_income: "Fixed deposit / savings",
  nps: "NPS",
  epf: "EPF",
  ppf: "PPF",
  rsu_espp: "RSU / ESPP",
  other: "Other",
};

export function formatAccountKind(kind: string | null | undefined): string {
  if (!kind) return "—";
  return ACCOUNT_KIND_LABELS[kind] ?? humanizeSlug(kind);
}

const INSTRUMENT_KIND_LABELS: Record<string, string> = {
  equity: "Equity",
  etf: "ETF",
  mutual_fund: "Mutual fund",
  sgb: "Sovereign Gold Bond",
  epf: "EPF",
  ppf: "PPF",
  fd: "Fixed deposit",
  nps: "NPS",
  custom: "Custom asset",
  bond: "Bond",
  rsu: "RSU",
  espp: "ESPP",
};

export function formatInstrumentKind(kind: string | null | undefined): string {
  if (!kind) return "—";
  return INSTRUMENT_KIND_LABELS[kind] ?? humanizeSlug(kind);
}

const EVENT_TYPE_LABELS: Record<string, string> = {
  OPENING_LOT: "Opening balance",
  BUY: "Buy",
  SELL: "Sell",
  SWITCH_IN: "Switch in",
  SWITCH_OUT: "Switch out",
  SWITCH_IN_MERGER: "Merger in",
  SWITCH_OUT_MERGER: "Merger out",
  TRANSFER_IN: "Transfer in",
  TRANSFER_OUT: "Transfer out",
  DIVIDEND: "Dividend",
  DIVIDEND_REINVEST: "Dividend reinvestment",
  INTEREST: "Interest",
  CONTRIBUTION: "Contribution",
  WITHDRAWAL: "Withdrawal",
  VALUATION: "Valuation",
  REDEMPTION: "Redemption",
  SGB_ISSUE: "SGB issue",
  RSU_VEST: "RSU vest",
  BONUS: "Bonus",
  SPLIT: "Split",
  CHARGE: "Charge",
  FEE: "Fee",
};

export function formatEventType(eventType: string | null | undefined): string {
  if (!eventType) return "—";
  return EVENT_TYPE_LABELS[eventType] ?? humanizeSlug(eventType);
}

export function formatTaxRuleRef(anchor: string | null | undefined): string {
  if (!anchor) return "Tax rules";
  const idx = anchor.indexOf("#");
  if (idx >= 0 && idx < anchor.length - 1) {
    return `Tax rules: ${humanizeSlug(anchor.slice(idx + 1))}`;
  }
  return "Tax rules";
}
