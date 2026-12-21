# Chavanni Documentation

Chavanni is a local-first Indian portfolio and tax workbench for a multi-PAN household. It runs on your own Linux machine, stores your ledger in a local SQLite WAL database, and uses only public market-data feeds.

## User guide

| Guide | What it covers |
| --- | --- |
| [Getting started](getting-started.md) | Direct and Docker Compose installs, first run, sample data, HTTPS hostname and passkeys, systemd, upgrading |
| [User guide](user-guide.md) | Imports, holdings and lots, reconciliation, Data Health, analytics, tax and income, settings |
| [Operations, backups & security](operations.md) | Data folders, what leaves your machine, scheduled jobs, backups and restore, privacy and access controls |
| [CLI & MCP](cli-and-mcp.md) | All CLI commands, job names, MCP tools, tokens and PAN limits |
| [Extensions](extensions.md) | Scoped extension tokens, Connections, Inbox → To review, standard statement JSON, change sets, cards and actions |
| [Runner](runner.md) | Optional local `chavanni-runner` UI/API, supervised instances, secrets and official marketplace |
| [Marketplaces](marketplace.md) | Marketplace/plugin format, custom sources, trust and authoring checklist |
| [FAQ](faq.md) | Common setup, import, privacy and troubleshooting questions |
| [Development](development.md) | Checks, tests, frontend commands, privacy scan and CI |

## Technical reference

- [Architecture](architecture.md) — processes, SQLite schema, ingestion pipeline, tax/analytics engine, interfaces and security
- [Tax rules](tax-rules.md) — each Indian tax rule with sources, evidence level and known code differences (not reviewed by a tax professional)
- [Tax examples](tax-examples.md) — worked examples with inputs, expected figures and workings (generated from test fixtures)
- [NPS](nps.md) — NPS holding model, scheme changes, charges, NAV feed terms and tax limits
- [Design language](design-language.md) — UI tokens, typography, number formatting, layout, accessibility and copy
- [AMFI fund class decisions](amfi-fund-class-decisions.md) — evidence behind mutual-fund tax-class classification

## Project

- [GitHub Issues](https://github.com/shantanugoel/chavanni/issues) — bug reports, planned features and enhancements
- [License](../LICENSE) — MIT
