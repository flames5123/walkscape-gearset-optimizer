# Playwright Tests for Stats Report Stale Detection

End-to-end tests for the stats-report stale-detection feature.

## Setup

The test infrastructure lives at `~/walkscape-overnight/playwright/` on
clouddesk. The spec file in this repo is the canonical version-controlled
copy; copy it over before running:

```bash
cp tests/playwright/stats-report-stale-detection.spec.ts \
   ~/walkscape-overnight/playwright/
```

## Running

```bash
cd ~/walkscape-overnight/playwright
npx playwright test stats-report-stale-detection.spec.ts
```

Or just one test by name:

```bash
npx playwright test --grep "stale-check returns expected envelope"
```

## What's covered

10 tests across 4 groups:

**Schema + API**
1. `/api/stats-report/stale-check` returns expected envelope
2. `/api/stats-report/state-changed` responds with stale_scope_count
3. `/api/stats-report/results-v2` returns category-grouped object

**Broadcast wiring**
4. Hide-toggle on a ring fires state-changed (programmatic toggle to
   handle collapsed accordions)
5. Import-modal completion fires immediate broadcast (verified via
   global helper presence)

**UI badges**
6. Stats-report nav button is in DOM (id=stats-report-nav-btn)
7. Annotator runs after page load and exposes window globals
8. Badge selector logic reaches expected DOM after stale state

**Stale-only optimize**
9. Optimize button sends stale_only=true when stale data exists

**Smoke**
10. Full smoke: cookies + page + APIs + globals all work

## Test-skip semantics

Several tests skip gracefully when their preconditions aren't met:

- Test 4 skips if no hide-checkboxes are in the DOM (testing site has no
  character imported, or items section hasn't loaded).
- Test 5 skips if the import button isn't visible (already imported).
- Test 9 skips if no stale state can be created (no prior optimizer run).

These are valid early-exit paths — they don't indicate failure.

## Session UUID

Tests use the dedicated testing session UUID:
`00000000-0000-0000-0000-000000000000`

## Failure artifacts

On test failure, screenshots + videos go to:
`~/walkscape-overnight/logs/playwright-output/`
