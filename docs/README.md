# Chavanni Documentation

Chavanni is a local-first Indian portfolio and tax workbench for a multi-PAN household. It runs on your Linux
machine, keeps the ledger in a local SQLite WAL database, and downloads only public market data.

## Start here

| Guide | Use it for |
| --- | --- |
| [Getting started](getting-started.md) | Direct install, Docker Compose, first run, HTTPS/passkeys, systemd, upgrading |
| [User guide](user-guide.md) | Importing, holdings, review, analytics, tax, settings |
| [Operations](operations.md) | Data folders, network access, backups/restore, security |
| [CLI & MCP](cli-and-mcp.md) | Core commands, jobs, MCP tools and scoped tokens |
| [FAQ](faq.md) | Common setup, privacy and calculation questions |

## Extensions

| Guide | Use it for |
| --- | --- |
| [Extensions](extensions.md) | Extension contract, Connections, scopes, review queue, actions |
| [Runner](runner.md) | Optional `chavanni-runner` local UI/API and process supervision |
| [Marketplaces](marketplace.md) | Official/custom marketplaces and plugin authoring |

## Engineering

| Guide | Use it for |
| --- | --- |
| [Architecture](architecture.md) | Processes, modules, storage, ingestion, analytics, interfaces, security |
| [Development](development.md) | Checks, tests, frontend commands, privacy scan, CI, releases |

## Domain reference

These documents are reference material for rules, evidence and formats. Exhaustive edge-case behavior is
enforced by the source and tests.

- [Tax rules](tax-rules.md) — rules, sources, evidence levels and known differences
- [Tax examples](tax-examples.md) — worked examples generated from fixtures
- [NPS](nps.md) — NPS model, NAV source terms and tax limits
- [Design language](design-language.md) — visual system, layout, components and accessibility
- [AMFI fund class decisions](amfi-fund-class-decisions.md) — evidence for mutual-fund classification

## Project

- [GitHub Issues](https://github.com/shantanugoel/chavanni/issues)
- [License](../LICENSE) — MIT
