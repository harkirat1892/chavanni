# Design Language

Chavanni is a modern Indian passbook: khadi paper, indigo ink, vermilion/marigold accents, serif figures,
square corners and ruled ledger tables. It should read like a financial document, not a generic SaaS
dashboard.

## Principles

1. **Numbers first:** exact, aligned, clearly labeled figures lead every screen.
2. **Scope always visible:** Family/PAN, bucket and period stay anchored in the top bar.
3. **Review before commit:** imports show new/duplicate/conflict counts before writing.
4. **Never color alone:** gains/losses/reconciliation pair color with symbols or labels.
5. **Private by default:** amounts mask with fixed-width `₹ •••••`; PAN/PRAN mask to `••••••XXXX` with
   per-item reveal; privacy mode hides all reveals.

## Accessibility and devices

- Desktop-first at 1280 px+ with full keyboard support; tablets/phones get bottom navigation and a More sheet.
- WCAG 2.2 AA contrast, visible 2 px focus rings, keyboard shortcuts, and screen-reader hints for hidden amounts.
- Phone layouts fit 360/390 px with no sideways page scroll; wide tables scroll inside their own container.
  Delete controls stay reachable, long names wrap, and holding/NPS cards keep key figures visible.

## Tokens and typography

Tokens live in `frontend/src/styles/theme.css` (`--cv-*`), read by ECharts through
`frontend/src/charts/theme.ts`. Light (`Khadi Paper & Indigo Ink`) and dark (`Night Passbook`) themes are
tuned separately; `system` is the default.

| Role | Light | Dark | Use |
| --- | --- | --- | --- |
| Surface / rail | `#f3ead8` / `#efe4cf` | `#10131c` / `#131724` | Page background and left rail |
| Raised / sunken | `#f8f2e4` / `#eadfc8` | `#171c2a` / `#0d1018` | Cards, table headers, bands |
| Ink / muted | `#1b2748` / `#6a6254` | `#ece6d8` / `#9a9586` | Text and labels |
| Rule / strong | `#d3c3a5` / `#b3a07e` | `#2b3245` / `#3e475c` | Ledger lines and borders |
| Accent / gold | `#a83424` / `#94600c` | `#e0836c` / `#dfa74b` | Actions/focus and secondary accent |
| Gain / loss | `#1f5d43` / `#a83424` | `#64c99a` / `#e0836c` | Deltas, always with `▲`/`▼` |
| Warning / error | `#94600c` / `#a83424` | `#e0aa50` / `#f08d7f` | Stale/conflicting/error states |

- **Charts:** only `--cv-chart-1..6` and area tokens, with light/dark sets tuned for both surfaces.
- **Fonts (self-hosted, no CDN):** Inter (UI), Source Serif 4 (figures/headings), IBM Plex Mono (ISINs,
  folios, PANs, keys), weights 400/600.
- **Shape and motion:** 2 px card radius, 1 px rules, no card shadows; 110–200 ms ease-out transitions only,
  disabled under `prefers-reduced-motion`. Numbers never animate.

## Numbers and money

Render monetary figures and returns through `<Money>` and `<ReturnBadge>` (`frontend/src/components/money/Money.tsx`).

| Case | Format |
| --- | --- |
| INR tables/details | Indian grouping (`₹4,21,38,560`); whole rupees in dense tables, exact in details/exports |
| Summary/chart axes | Compact (`₹1.25 L`, `₹4.21 Cr`) |
| Change | `▲ +₹12,430 (+2.4%)` / `▼ −₹12,430 (−2.4%)` with true minus |
| Returns | `TWR · portfolio` or `XIRR · your money`, 1 decimal (`p.a.` when annualized) |
| Unknown | `—`, never `₹0` |
| Bonus-stripping adjustment | Separate line with “Not verified” note; paid cost stays invested/cost basis |
| Data quality | One shared `<QualityBadge>` (`exact`, `estimated`, `unknown`, `incomplete`) explains reasons/impact and links to the fix |
| Feed freshness | `Prices as of 16 Dec · Last checked 23:30` (IST), based on data date |
| Privacy mode | Fixed-width `₹ •••••`; percentages remain visible |

## Layout and navigation

- **Left rail:** numbered sections — Summary, Holdings, Quality, Imports, Reconcile, Tax, Settings — with
  plain-text counts for items needing attention; the ¼ coin mark and serif wordmark head the rail.
- **Scope bar:** Family/PAN + bucket + privacy toggle, theme, command palette, shortcuts, sign-out. Present on
  portfolio, quality, tax, reconcile and look-through screens.
- **Right panel:** from 1500 px, non-modal beside tables (focus stays on page; Esc returns to row). Below 1500
  px it is a modal slide-over that traps focus. The command palette sits above panels; Esc/Tab act only on the
  topmost layer. Deep-linked via hash (for example `#holdings?instrument=<id>`).
- **Keyboard:** `Ctrl/Cmd+K` palette, `P` privacy, `/` table filter, `?` shortcuts, `Esc` close, `g` +
  `o/h/d/t/i/r/l/s` navigation. Tab order follows visible controls; “Explain…” links are consecutive in tab
  order.
- **States:** skeleton loaders for tabs; inline errors beside their cause plus top banner only for app-wide
  faults. Lost connection shows “Chavanni can't be reached” with Try again. Failed refreshes show errors
  beside last successful figures and hide them when the person/scope changed. Retryable saves explain that
  pressing Save again is safe. First-run screens offer Import statements vs Explore sample data; sample mode
  shows a persistent banner with Leave. Empty states are neutral and explain what will appear.

## Components and copy

- **Primitives (`frontend/src/components/`):** `LedgerTable` (sticky header/first column, sorting, filtering,
  totals; phone card views), `LedgerChart`, `CommandPalette`, `InfoTip`, `ToggleSwitch`, `QualityBadge`.
- **Voice:** sentence-case, direct, one caveat per screen. Full tax wording lives in rule
  explanations/disclosures; the Tax screen permanently shows the API-supplied disclaimer and checked date.
  Technical format names appear beside plain descriptions only where users need to recognize a file.
