# User Guide

Chavanni is an end-of-day portfolio and tax worksheet. It keeps an append-only ledger of transactions and
shows how each figure was derived.

## Navigation, scope and privacy

- **Portfolio:** Overview, Holdings, Data Health, Overlap & Risk.
- **Operations:** Inbox & Sync, Reconcile.
- **Tax & System:** Tax & Income, Settings.
- **Scope bar:** Family or one PAN, plus asset bucket (`All`, `MFs`, `Stocks`, `ETFs`, `NPS`, `Fixed/Gold`).
  Scope stays visible across screens.
- **Privacy:** `P` or Privacy button masks amounts with `₹ •••••` (fixed width). PANs are always masked
  (`••••••XXXX`); each PAN has an eye button, and privacy mode hides all. PRANs are masked similarly.
- **Keyboard:** `Ctrl/Cmd+K` command palette; `/` filters table; `?` shortcuts; `Esc` closes panels; `g` +
  `o/h/d/t/i/r/l/s` jumps to pages.
- **Right panel:** On wide screens holding/manual-entry panels sit beside the table; below 1500 px they become
  modal slide-overs.

## Statements

Supported files: detailed CAMS/KFintech CAS PDF, NSDL/CDSL CAS PDF, Zerodha tradebook CSV/XLSX, CDSL Easi
DPC9/UDiFF CSV, Chavanni CSV and column-mapped CSV/XLSX.

### Preview and commit

Preview runs before any ledger write and shows `+ New`, `= Duplicate`, `Already counted`, `≈ Settles existing
broker trades`, `? Needs answer` and `! Conflict`, plus account/PAN routing. Commit waits for required
answers.

- **Passwords:** saved CAS passwords are encrypted locally. PDF/XLSX parsing runs in bounded child processes.
- **Conflicts/duplicates:** differences are shown; skipped choices are remembered.
- **Account ownership:** choose PAN or use file PAN. Folio/demat/PRAN identifiers are normalized; an
  identifier owned by another single holder is refused, joint holdings go to the joint account.
- **Depository/broker matching:** CDSL/NSDL rows match broker trades within 5 calendar days; only unexplained
  units are added.
- **Column mapping:** map unknown CSV/XLSX columns and save mappings for matching files.

### History and undo

**Inbox & Sync → Import history** lists commits, supports undo and re-read after parser fixes. Undo replays
remaining imports, keeping manual edits and prior decisions; new unmatched settlements may need confirmation.
Removed holdings remain suppressed from later imports until restored in **Settings → Ignored Instruments** or
hidden rows are cleared by undoing all relevant imports.

## Holdings and manual entries

**Holdings** has three views: Positions, Open lots (FIFO cost/date/term), and Ledger events.

**Add transaction / asset** supports buys, sells, opening balances, dividends, interest, splits, bonuses,
EPF/PPF deposits/withdrawals, SGB issues, transfers and stated balances. Dates are `YYYY-MM-DD` (IST, not
future). If a manual edit leaves a sale larger than holdings on that date, the app warns and requires
confirmation.

### NPS

Dedicated Tier I/Tier II panel:

- Contributions are purchases with units, NAV and optional employee/employer/voluntary split.
- Scheme changes move units between schemes in a tier or Tier II → Tier I (not reverse); cost/dates follow.
- Charges cancel units without a taxable sale.
- Tier I is **Locked**. Withdrawals/exit tax/Tier II sales are not supported; NPS is excluded from gains,
  harvesting and set-off.
- Bulk Protean NAV download is **off by default**; manual NAV entry is supported. See [NPS](nps.md).

## Reconcile and Data Health

- **Reconcile** compares statement balances with replayed ledger at statement dates: matches, mismatches, and
  “can't compare” when multiple explanations exist.
- **Data Health** lists issues making figures estimated/unknown/incomplete, with affected counts/value and links to fix.
- Quality states: `exact`, `estimated`, `unknown`, `incomplete`. Unknown values show `—`, never `₹0`;
  statement values are never presented as known cost/date.

## Analytics and look-through

- **Overview:** net worth, invested, unrealized P&L, **TWR · portfolio** vs **Nifty 50** (percentage-point
  difference), **XIRR · your money**, asset/market-cap mix, freshness/timing notes.
- **Look-through:** combines direct shares, ETFs and fund disclosures; coverage covers only listed weights.
  Base is shares/ETFs/MFs at market value; SGB, EPF, PPF, bonds and other assets are excluded/uncovered. Shows
  effective stock count (`1 / Σw²`), top-10 concentration, SEBI Feb-2026 pairwise fund overlap, regular vs
  direct fee drag, and uncovered reasons.
- **Notes** can be snoozed and reappear if the issue grows or changes; **Fee audit** lists regular-plan funds detected.

## Tax & Income

Per person and financial year:

- **Realized gains / Schedule 112A:** FIFO by section/rate, 31 Jan 2018 grandfathering, 23 July 2024 rate
  split, explicit unknown/incomplete handling.
- **Harvesting:** gain/loss suggestions and exemption headroom; restricted/unverified items marked.
- **Dividends & Interest:** quarterly income including EPF/PPF treatment.
- **Tax pack:** one zip with printable `summary.html`, capital gains/Schedule 112A/income/dividend/rules CSVs;
  available even when incomplete, with missing items listed.
- **Disclaimer:** permanent checked date and *“Estimate, not tax advice. Rules checked against published
  sources on <date>. Not reviewed by a tax professional.”* Estimate leaves out surcharge, cess, slab-dependent
  items, some set-off/TDS unless shown.

Chavanni does not file returns, fetch email, connect broker OAuth, trade or stream intraday ticks.
Rules/evidence: [Tax rules](tax-rules.md); worked cases: [Tax examples](tax-examples.md).

## Settings

- **Family:** add/edit PANs and labels, primary PAN, account ownership.
- **Accounts & links:** assign broker accounts to demats/funds; explicit “separate units” option; never
  guesses links that change figures.
- **Sync & Backups:** schedules, staleness thresholds, per-holding lookups, backup/restore, second folder,
  encrypted backup, raw statements, ignored instruments.
- **Security & Secrets:** passkeys, recovery key, sessions, encrypted secrets, MCP/extension tokens (expiry,
  PAN limits).
- **Appearance:** light/dark/system theme. See [Design language](design-language.md).
