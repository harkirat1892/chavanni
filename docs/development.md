# Development & Verification

## Full check

```bash
./scripts/check.sh
```

This runs:

1. `ruff` lint on `src` and `tests`
2. privacy scan of tracked files
3. full pytest suite (parallel non-speed tests, then `speed` tests alone)
4. OpenAPI export + TypeScript schema drift check
5. frontend typecheck, Vitest component tests, production build
6. first-page JavaScript size check (250 KB gzip limit)
7. Playwright browser tests

Run targeted tests with `uv run pytest ...`. Browser tests start their own servers on free ports with
temporary data/config folders.

## Frontend checks

```bash
pnpm --dir frontend typecheck
pnpm --dir frontend test
pnpm --dir frontend build
node scripts/check_frontend_size.mjs
pnpm --dir frontend exec playwright test
pnpm --dir frontend test:e2e:install   # install Chromium if missing
```

Coverage includes empty/one-PAN/two-PAN/journey data sets, sample mode isolation, 360/390/768/1280 px phone
layouts, axe accessibility checks in light/dark themes, keyboard-only imports, panel focus, command palette,
and privacy masking. Tests block external network calls and never touch real data folders.

## Test policy

- Assert behavior, figures, privacy and accessibility contracts.
- Locate UI by role, label, URL or stable `data-testid`, not copy or CSS classes.
- Pin dates/clock through `chavanni.core.clock` / test fixtures; business dates are IST dates, timestamps UTC.
- Tests are hermetic: no real network, no real home folders, temporary SQLite databases. `runner_http` marks
  the loopback-only runner tests that deliberately start a local HTTP server.

## Privacy scan

`scripts/check_private_data.py` fails tracked files containing PAN-shaped text (except allow-listed made-up
PANs in `scripts/privacy-allowlist.txt`), home-directory paths or private hostnames/IPs. A single line may opt
out with `privacy-scan: allow`; personal patterns can be added in the untracked `.git/info/private-patterns`.
Binary files (NUL in first 8 KB) are skipped, so never commit raw statements.

## Runner and extensions

- Runner code/tests live in `src/chavanni_runner/` and `tests/runner/test_runner_*.py`; `scripts/check.sh` includes them.
- Runner loopback tests are marked `runner_http`.
- Official marketplace plugin authoring lives in the separate
  [chavanni-extensions](https://github.com/shantanugoel/chavanni-extensions) repo.
- Cross-repo smoke against a local extension checkout:

```bash
CHAVANNI_EXTENSIONS_DIR=/path/to/chavanni-extensions uv run pytest -q tests/runner/test_runner_official_marketplace.py
```

- Runner container: same root `Dockerfile`/image as Chavanni, run as the `runner` service in
  `docker-compose.yml` (host networking; remove the service if testing without it).

## CI

GitHub Actions (`.github/workflows/ci.yml`) runs `scripts/check.sh`, a second pytest pass under
`TZ=Asia/Kolkata`, and the cross-repo official marketplace smoke against `chavanni-extensions` main.
Fresh-install jobs verify direct installs and Docker Compose with the shared image, including runner
command/status and the web app.

## Releases

Releases are created by pushing a version tag; nothing is published manually from a branch. Add a concise bulleted release section for the version to `CHANGELOG.md` (`## [0.3.2] - YYYY-MM-DD`) covering what changed for users since the last release. Keep the version in sync in `pyproject.toml`, `uv.lock`, `src/chavanni/__init__.py` and `frontend/package.json`, commit the change to `main` after CI passes, then push the tag:

```bash
git tag -a v0.3.2 -m "Chavanni 0.3.2"
git push origin v0.3.2
```

The release workflow verifies version consistency, builds/pushes multi-arch images to
`ghcr.io/shantanugoel/chavanni`, ensures package visibility, and creates the GitHub Release.
