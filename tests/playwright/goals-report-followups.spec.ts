/**
 * Goals Report follow-ups — fast UI-only Playwright tests.
 *
 * Covers items from .kiro/GOALS_REPORT_PENDING_TESTS.md that don't require
 * starting a full optimization run. Items requiring completed run state
 * (chest_recipes data, multi-chest activities, pet variants in results)
 * are NOT covered here — see the manual-verification list at the bottom
 * of the tracking doc.
 *
 * Items covered (by tracking-doc number):
 *   - Item 2: location/service icons render without 404s
 *   - Item 4: sticky headers stack (position:sticky + z-index ordering)
 *   - Item 6 + 8: Cancel button DOM + restyle (red .cancel-optimize-btn,
 *                 no icon, hidden when no run in progress)
 *   - Item 11: (!) badge has no `title=` attribute (tooltip removed)
 *   - Bonus: stats-report-page constructs cleanly + hydration helpers exist
 *
 * Items DELIBERATELY skipped (need running optimization or post-run state):
 *   - Item 1 (!) badge polish — depends on stale state in DB
 *   - Item 3 (slot alts popup) — needs chests_recipes results rendered
 *   - Item 5 (Cave diving multi-skill) — needs xp run results
 *   - Item 7 (auto-resume) — requires container restart
 *   - Item 9 (nav loading hydrate) — requires running run
 *   - Item 10 (optimize button hourglass mid-run) — requires running run
 *   - Item 12 (pet icon variant) — needs xp results + character pets
 *   - Item 13 (chest filter) — requires starting a run
 *   - Item 14 (steps/all chests) — requires completed multi-chest run
 *
 * Run via:
 *   cd ~/walkscape-overnight/playwright
 *   npx playwright test goals-report-followups.spec.ts
 */

import { test, expect, Page } from '@playwright/test';

const SESSION_UUID = '00000000-0000-0000-0000-000000000000';
const HOST = 'walkscapetest.flamesandvoltiply.com';
const BASE = `https://${HOST}`;

async function setSessionCookie(page: Page) {
  await page.context().addCookies([{
    name: 'session_uuid',
    value: SESSION_UUID,
    domain: HOST,
    path: '/',
    httpOnly: false,
    secure: true,
    sameSite: 'Lax',
  }]);
}

async function dismissAnnouncementsModal(page: Page) {
  const modal = page.locator('#announcements-modal.show');
  const appeared = await modal.waitFor({ state: 'visible', timeout: 3000 })
    .then(() => true).catch(() => false);
  if (appeared) {
    await page.locator('#announcements-ok').click();
    await modal.waitFor({ state: 'hidden', timeout: 2000 }).catch(() => {});
  }
}

async function openApp(page: Page) {
  await setSessionCookie(page);
  await page.goto(BASE, { waitUntil: 'domcontentloaded' });
  await dismissAnnouncementsModal(page);
}

async function openGoalsReport(page: Page) {
  await openApp(page);
  // Click the goals report nav button (id from existing spec).
  const navBtn = page.locator('#stats-report-nav-btn');
  await navBtn.waitFor({ state: 'visible', timeout: 10_000 });
  await navBtn.click();
  // Wait for the page container to render.
  await page.locator('.stats-report-page').waitFor({ state: 'visible', timeout: 5000 });
  // Allow the initial-status fetch to settle.
  await page.waitForTimeout(800);
}

// ────────────────────────────────────────────────────────────────────────────

test.describe('Goals report — Item 2: location/service icons render without 404s', () => {
  test('no /assets/icons/locations/*.svg 404s on goals report page', async ({ page }) => {
    const failedRequests: string[] = [];
    page.on('response', resp => {
      const url = resp.url();
      if (resp.status() === 404 && url.includes('/assets/icons/locations/')) {
        failedRequests.push(`${resp.status()} ${url}`);
      }
    });
    await openGoalsReport(page);
    // Scroll to surface lazy-loaded rows that may carry recipe-row icons.
    await page.evaluate(() => {
      const el = document.querySelector('.stats-report-page');
      if (el) (el as HTMLElement).scrollTop = (el as HTMLElement).scrollHeight;
    });
    await page.waitForTimeout(1500);
    expect(failedRequests, `404s found: ${failedRequests.join('\n')}`).toEqual([]);
  });

  test('azurazera + bilgemont_port slugified URLs are NOT generated (catalog lookup wins)', async ({ page }) => {
    const seenUrls = new Set<string>();
    page.on('request', req => {
      const url = req.url();
      if (url.includes('/assets/icons/locations/')) {
        seenUrls.add(url);
      }
    });
    await openGoalsReport(page);
    await page.waitForTimeout(2000);
    const bad = [...seenUrls].filter(u =>
      u.endsWith('/azurazera.svg') || u.endsWith('/bilgemont_port.svg')
    );
    expect(bad, `slugified URLs hit instead of catalog icon_name: ${bad.join('\n')}`).toEqual([]);
  });
});

// ────────────────────────────────────────────────────────────────────────────

test.describe('Goals report — Item 4: sticky headers (3 levels)', () => {
  test('section / cat / skill headers all have position:sticky', async ({ page }) => {
    await openGoalsReport(page);
    // Even without results, the section headers exist (the WTO panel + at
    // least the section scaffolding). Open one of the configured sections
    // by clicking its header — but if results haven't been computed,
    // the section may collapse to empty.
    //
    // Simpler check: query the CSS rules directly for position:sticky on
    // the three classes.
    const stickyMap = await page.evaluate(() => {
      // Use exact selectorText match to avoid grabbing descendant rules
      // (e.g. ".stats-report-section.open > .stats-report-section-header > .stats-report-arrow"
      // contains the substring ".stats-report-section-header" but doesn't
      // declare position).
      const findPositionRule = (selector: string) => {
        for (const sheet of Array.from(document.styleSheets)) {
          let rules;
          try { rules = sheet.cssRules; } catch { continue; }
          if (!rules) continue;
          for (const rule of Array.from(rules)) {
            if (rule.constructor.name === 'CSSStyleRule') {
              const r = rule as CSSStyleRule;
              if (r.selectorText === selector && r.style.position) {
                return r.style.position;
              }
            }
          }
        }
        return '';
      };
      return {
        section: findPositionRule('.stats-report-section-header'),
        cat: findPositionRule('.stats-report-cat-header'),
        skill: findPositionRule('.stats-report-skill-header'),
      };
    });
    expect(stickyMap.section).toBe('sticky');
    expect(stickyMap.cat).toBe('sticky');
    expect(stickyMap.skill).toBe('sticky');
  });

  test('stacking order: section z-index 30 > cat 20 > skill 10', async ({ page }) => {
    await openGoalsReport(page);
    const zMap = await page.evaluate(() => {
      const findZ = (selector: string) => {
        for (const sheet of Array.from(document.styleSheets)) {
          let rules;
          try { rules = sheet.cssRules; } catch { continue; }
          if (!rules) continue;
          for (const rule of Array.from(rules)) {
            if (rule.constructor.name === 'CSSStyleRule') {
              const r = rule as CSSStyleRule;
              if (r.selectorText && r.selectorText === selector) {
                const z = r.style.zIndex || '';
                if (z) return parseInt(z, 10);
              }
            }
          }
        }
        return null;
      };
      return {
        section: findZ('.stats-report-section-header'),
        cat: findZ('.stats-report-cat-header'),
        skill: findZ('.stats-report-skill-header'),
      };
    });
    expect(zMap.section).not.toBeNull();
    expect(zMap.cat).not.toBeNull();
    expect(zMap.skill).not.toBeNull();
    expect(zMap.section!).toBeGreaterThan(zMap.cat!);
    expect(zMap.cat!).toBeGreaterThan(zMap.skill!);
  });

  test('result-row has isolation:isolate so rank glow stays contained', async ({ page }) => {
    await openGoalsReport(page);
    const isolation = await page.evaluate(() => {
      for (const sheet of Array.from(document.styleSheets)) {
        let rules;
        try { rules = sheet.cssRules; } catch { continue; }
        if (!rules) continue;
        for (const rule of Array.from(rules)) {
          if (rule.constructor.name === 'CSSStyleRule') {
            const r = rule as CSSStyleRule;
            if (r.selectorText === '.stats-report-result-row') {
              return r.style.isolation || '';
            }
          }
        }
      }
      return '';
    });
    expect(isolation).toBe('isolate');
  });

  test('--sticky-section-h and --sticky-cat-h CSS vars are defined on .stats-report-page', async ({ page }) => {
    await openGoalsReport(page);
    const vars = await page.evaluate(() => {
      const el = document.querySelector('.stats-report-page') as HTMLElement | null;
      if (!el) return null;
      const cs = getComputedStyle(el);
      return {
        section: cs.getPropertyValue('--sticky-section-h').trim(),
        cat: cs.getPropertyValue('--sticky-cat-h').trim(),
      };
    });
    expect(vars).not.toBeNull();
    expect(vars!.section).toMatch(/^\d+px$/);
    expect(vars!.cat).toMatch(/^\d+px$/);
  });
});

// ────────────────────────────────────────────────────────────────────────────

test.describe('Goals report — Item 6+8: Cancel button DOM + restyle', () => {
  test('cancel button is in DOM, has cancel-optimize-btn class, hidden when no run', async ({ page }) => {
    await openGoalsReport(page);
    const btn = page.locator('#stats-report-cancel-btn');
    await expect(btn).toHaveCount(1);
    await expect(btn).toBeHidden();
    // Class check: should use the shared red .cancel-optimize-btn class
    // (matches column-3 cancel button).
    const hasClass = await btn.evaluate(el => el.classList.contains('cancel-optimize-btn'));
    expect(hasClass).toBe(true);
  });

  test('cancel button text is just "Cancel" (no icon, no leading svg)', async ({ page }) => {
    await openGoalsReport(page);
    const btn = page.locator('#stats-report-cancel-btn');
    // Force visible for inner text inspection — DOM exists even when display:none.
    const innerText = await btn.evaluate(el => (el as HTMLElement).textContent?.trim() || '');
    expect(innerText).toBe('Cancel');
    const svgCount = await btn.locator('svg').count();
    expect(svgCount, 'cancel button should not contain an svg icon').toBe(0);
  });

  test('cancel button computed background is red-ish (#dc2626 rgb 220,38,38)', async ({ page }) => {
    await openGoalsReport(page);
    // Force-show the button to read computed styles (display:none → no
    // computed bg-color). We add a temporary inline display:flex.
    await page.evaluate(() => {
      const b = document.querySelector('#stats-report-cancel-btn') as HTMLElement | null;
      if (b) b.style.display = 'inline-flex';
    });
    const bg = await page.locator('#stats-report-cancel-btn').evaluate(el =>
      getComputedStyle(el).backgroundColor
    );
    // Accept either rgb() or rgba() -- styles.css uses #dc2626 = rgb(220, 38, 38).
    expect(bg).toMatch(/^rgba?\(220,\s*38,\s*38(,|\))/);
  });
});

// ────────────────────────────────────────────────────────────────────────────

test.describe('Goals report — Item 11: (!) icon title= tooltip removed', () => {
  test('topbar (!) badge has no title attribute', async ({ page }) => {
    await openApp(page);
    // The annotator runs after page load and may add a topbar badge if
    // the session has stale scopes. If the badge isn't there yet (no
    // stale state), this test is a no-op pass — we just verify any
    // existing topbar badge has no title.
    await page.waitForTimeout(2500);
    const titles = await page.evaluate(() => {
      const navBtn = document.querySelector('#stats-report-nav-btn');
      if (!navBtn) return null;
      // Topbar badge has dataset.staleTopbar='1'.
      const topbarBadges = Array.from(navBtn.querySelectorAll('[data-stale-topbar="1"]'));
      return topbarBadges.map(b => (b as HTMLElement).getAttribute('title') || '');
    });
    if (titles === null || titles.length === 0) {
      test.skip(true, 'No topbar (!) badge present (no stale state) — nothing to assert');
      return;
    }
    for (const t of titles) {
      expect(t, 'topbar (!) badge should have no title= tooltip').toBe('');
    }
  });

  test('per-section (!) badges (if any rendered) have no title attribute', async ({ page }) => {
    await openGoalsReport(page);
    await page.waitForTimeout(1500);
    const titles = await page.evaluate(() => {
      // Per-section badges have dataset.staleCat or dataset.staleSub but
      // NOT dataset.staleTopbar. They live inside the goals-report DOM.
      const badges = Array.from(document.querySelectorAll(
        '[data-stale-cat], [data-stale-sub]'
      )).filter(b => !(b as HTMLElement).dataset.staleTopbar);
      return badges.map(b => (b as HTMLElement).getAttribute('title') || '');
    });
    if (titles.length === 0) {
      test.skip(true, 'No per-section (!) badges rendered — nothing to assert');
      return;
    }
    for (const t of titles) {
      expect(t, 'per-section (!) badge should have no title= tooltip').toBe('');
    }
  });
});

// ────────────────────────────────────────────────────────────────────────────

test.describe('Goals report — bonus: page hydration + helpers exist', () => {
  test('stats-report-page constructs and shows Optimize Selected button', async ({ page }) => {
    await openGoalsReport(page);
    const optBtn = page.locator('#stats-report-optimize-btn');
    await expect(optBtn).toHaveCount(1);
    // Idle state (no run in progress) — text should be "Optimize Selected".
    const idleText = await optBtn.evaluate(el => (el as HTMLElement).textContent?.trim() || '');
    expect(idleText).toContain('Optimize Selected');
  });

  test('Reset + Cancel buttons coexist in the WTO action row', async ({ page }) => {
    await openGoalsReport(page);
    await expect(page.locator('#stats-report-reset-btn')).toHaveCount(1);
    await expect(page.locator('#stats-report-cancel-btn')).toHaveCount(1);
  });

  test('/api/stats-report/cancel endpoint exists (returns no_run when no run active)', async ({ page }) => {
    await openApp(page);
    const resp = await page.request.post(`${BASE}/api/stats-report/cancel`, {
      headers: { 'Content-Type': 'application/json' },
      data: '{}',
    });
    expect(resp.status()).toBe(200);
    const body = await resp.json();
    // Shape: {success: true|false, no_run?, cancelled_run_id?, killed_workers?}
    expect(body).toHaveProperty('success');
    if (!body.success) {
      expect(body.no_run).toBe(true);
    }
  });
});
