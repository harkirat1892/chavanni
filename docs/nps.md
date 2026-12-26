# NPS (National Pension System) holdings

Chavanni keeps NPS schemes in the same append-only ledger as other instruments: one `nps` instrument per scheme and tier, one `nps` account per PRAN and tier.

## Model

- **Instrument:** `kind = 'nps'`. `ticker` and `metadata.scheme_code` hold the scheme code; `amc`/`metadata.pension_fund_manager` hold the pension fund manager; `metadata.asset_class` is `E`, `C`, `G`, or `A` when known; `metadata.tier` is `I` or `II`. A scheme is identified by scheme code + tier.
- **Account:** `kind = 'nps'`, `institution` = `NPS Tier I` or `NPS Tier II`, `external_id` = the 12-character PRAN. Screens, previews, logs, errors, and MCP mask PRANs to `******XXXX` (last four only); the raw value stays in the database and full archive so restore works.
- **Contributions:** stored as `BUY` with units and amount = units × NAV. Optional `detail` fields `employee_amount`, `employer_amount`, `voluntary_amount`; if any is entered, all three must add up to the total. Forms, edits, and Chavanni CSV accept the same fields.
- **Scheme changes:** a non-taxable move between schemes in a tier, or Tier II → Tier I (Tier I → Tier II is refused). Exactly two rows share one `change_id` and are marked `nps_scheme_change`: a zero-cost `TRANSFER_OUT` and a zero-cost `TRANSFER_IN`. No cost, acquisition date, or source-lot id is stored on either row. Units out and in differ when NAVs differ; the form, API (`units_out`/`units_in`), and CSV take both. The form proposes `units_out × NAV_out ÷ NAV_in` when both NAVs exist and notes that the statement's figure is better; otherwise type both.
- **Replay across changes:** `match_nps_scheme_changes` in `core/ledger/moves.py` carries cost, fees, and original purchase dates through the `change_id` link: source FIFO lots close and their slices become destination lots, so backdated contributions, charges, changes, edits, deletions, and undo recompute correctly. Chains and same-day changes replay in dependency order; cycles settle with repeated passes. Arriving lot shares round to 8 decimals with the last share taking the remainder; partial-cost slices round to paise and subtract exactly from the source. A shortfall leaves missing units with unknown cost, never a made-up cost.
- **Pair integrity:** both rows are one thing. Deleting any row reverses both in one transaction (confirmation says so); editing one is refused — delete the change and re-enter it. CSV/manual/archive cannot bring in half a change. Imports check only rows they insert/replace and existing rows of the same change. Archive validation looks at active rows only, so a fully reversed change is not half. Undo takes in the other scheme of every linked change repeatedly, so chains undo whole in either order.
- **Charges:** stored as a `TRANSFER_OUT` marked `nps_charge` with zero amount. Units are cancelled without a taxable sale or unvalued transfer, leaving remaining cost on remaining units so gain/loss shows value lost. Unknown cost stays unknown. If all units are cancelled, the cost carries to the next contribution in that scheme and tier. Shortfalls use the ordinary 409 confirmation.
- **NAV:** stored in `prices` (`protean_nps_nav` from the official bulk file, or `manual`). One validator handles feed, manual entry, CSV, and archive: plain ASCII decimal, above zero, up to 15 integer / 8 decimal digits, no exponents or underscores. Feed rows must be dated on or before the requested file's date (within the 7-day lookback window) and not in the future, with each row stored under its own NAV date; otherwise the whole file is refused. Prices load for any NPS instrument with ledger events and travel in the full archive.
- **Returns and health:** after a scheme change, that scheme's own XIRR is left out with reason "units moved between NPS schemes" (`nps_scheme_change`), shown in holding, NPS panel, API, and MCP. Person, family, and whole NPS-bucket returns still count both sides. `DIVIDEND`/`INTEREST` on NPS are refused; a contribution needs NAV > 0. When replay carries cost and dates through a change, rows show no unknown-cost/date/value labels and Quality adds no item; otherwise Quality names the original old scheme and missing contribution with a link to add it (never an edit of the change row). Matched own-account transfers and fund mergers use the same replay-aware event-quality rule.
- **PRAN masking:** follows account kind, never number shape. Fund folios stay as stored. Logs mask PRANs known from the database or following the word "PRAN" (including spaces/dashes and `pran=...`), while unrelated 12-digit numbers such as timestamps stay.

## Tax

NPS withdrawals, exit/annuity tax, and Tier II sales are **not supported**. The app shows **"NPS tax isn't supported yet"** and never a figure or ₹0 as if known. NPS is left out of realized capital gains, loss set-off, harvesting suggestions, and bonus stripping. Tier I is marked **Locked** and no screen offers withdrawals. Holding detail, NPS panel, tax report row, and MCP output use the same wording.

## Official bulk NAV source (off by default)

Automatic download of the daily Protean eGov (NPS CRA) bulk NAV file is **off by default** (`app_settings.nps_nav_feed_enabled = false`):

`https://www.npscra.proteantech.in/download/NAV_File_DDMMYYYY.zip`

Turn it on only in **Holdings → NPS** with "Download NPS NAVs automatically". Nothing is requested before that. The switch sits beside one sentence describing the download and a link to the terms.

### Terms

The Protean CRA Terms of Use (<https://www.npscra.proteantech.in/terms-of-use.php>, checked 19 December 2026) permit downloadable information only for personal, non-commercial informational use, prohibit copying/posting it on a networked computer or broadcasting it, and prohibit modification, reuse on another website or networked environment, or other non-personal use without written consent. Those clauses do not clearly allow a self-hosted server on a network to fetch this file automatically, hence the opt-in. Chavanni makes no claim that the terms allow it; users choose for themselves and should leave it off if unsure or for commercial use.

When enabled, Chavanni sends plain `GET` requests with the generic `User-Agent: Mozilla/5.0`, no cookies or authentication, and nothing about the user or project. It sends no holdings, schemes, PAN, or PRAN list; it matches downloaded scheme codes to local records and leaves the content unmodified locally. A sync makes at most a few requests (one per recent weekday, looking back at most 7 calendar days). HTTP 429/5xx answers are errors and retry next run; a night with no published file does not invent a NAV.

### Format

The ZIP contains a headerless CSV `NAV_File_DDMMYYYY.out` with six columns:

```
NAV date (MM/DD/YYYY), PFM ID, PFM name, scheme ID, scheme name, NAV
```

A file observed 17 December 2026 had 295 rows (ignoring `__MACOSX/._...` metadata) with values such as `12/17/2026,PFM001,SBI PENSION FUNDS PRIVATE LIMITED,SM001003,SBI PENSION FUND SCHEME E - TIER I POP,59.0291`. The 18 December file was not yet published when checked on 19 December morning (HTTP 404), so sync falls back over recent weekdays. The date-in-filename URL appears stable but is an undocumented website download, not a published API; a change shows up as a failed sync in Quality. Parsing is strict: wrong column count, invalid/future date, date after the requested file date or older than the 7-day lookback window, invalid PFM/scheme/name or NAV (plain decimal > 0, at most 8 decimals), duplicate conflicting row for the same scheme and date, or damaged/empty ZIP refuses the whole file before writing any price. Daily files occasionally include prior-business-day rows alongside the file's date (for example, a pension fund publishing both yesterday's and today's NAVs); each valid row is stored under its own NAV date. Only schemes already in the ledger receive prices; the catalogue is not created from the feed.

NPS Trust's `https://npstrust.org.in/nav-report-excel` is not used: it has no terms allowing automated download and says "All rights reserved".

### Entering NAVs without the feed

Use **Holdings → NPS → Enter NAV** (`POST /api/nps/schemes/{instrument_id}/nav`, stored with source `manual`), or import a full ledger archive whose `prices.csv` carries `protean_nps_nav`/`manual` rows. Missing or old NAVs appear in Quality as `price_missing`/`price_stale` like other holdings.
