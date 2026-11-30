import { expect, test, type Page } from '@playwright/test';

/** Workspace layout against the real /api/v2: zones, readout, page sizes, leader lines, no sideways scroll. */
const JOB = '20261127_nordwind_analytics';
const WIDTHS = [360, 900, 1440, 2560, 5120] as const;
const ZONE: Record<number, string> = { 360: 'one', 900: 'two', 1440: 'three', 2560: 'four', 5120: 'four' };

async function open(page: Page, width: number, scheme: 'light' | 'dark' = 'light'): Promise<void> {
  await page.emulateMedia({ colorScheme: scheme });
  await page.setViewportSize({ width, height: 1100 });
  await page.goto(`./#workspace/${JOB}`);
  await expect(page.locator('[data-fit-note]')).toBeVisible();
  await expect(page.locator('.pages .leaf').first()).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  // Let pagination and leader lines settle (two frames).
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
}

async function readout(page: Page) {
  return page.evaluate(() => ({
    headline: document.querySelector('[data-fit-headline]')?.textContent?.trim(),
    note: document.querySelector('[data-fit-note]')?.textContent?.trim(),
    band: document.querySelector('.pages .leaf .spare span')?.textContent?.trim() ?? null,
    ruler: document.querySelector('.pages .leaf .ruler .spare-lbl')?.textContent?.trim() ?? null,
    zone: document.querySelector('.bench')?.getAttribute('data-zone'),
    pages: document.querySelectorAll('.pages .leaf').length,
  }));
}

for (const scheme of ['light', 'dark'] as const) {
  test(`no horizontal scroll from 360 to 5120 (${scheme})`, async ({ page }) => {
    for (const width of WIDTHS) {
      await open(page, width, scheme);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `sideways scroll at ${width}px`).toBeLessThanOrEqual(0);
      expect((await readout(page)).zone).toBe(ZONE[width]);
    }
  });
}

// The five widths above miss overflow that only shows between them (the ruler's "N spare"
// label at 990-1389px, the header's right-hand group at 458-500px), so sweep every 10px too.
test('no horizontal scroll at any width from 360 to 2000', async ({ page }) => {
  test.setTimeout(180_000);
  const scrolled: string[] = [];
  for (let width = 360; width <= 2000; width += 10) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`./#workspace/${JOB}`);
    await expect(page.locator('.pages .leaf').first()).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (overflow > 0) scrolled.push(`${width}px (+${overflow})`);
  }
  expect(scrolled, 'widths that scroll sideways').toEqual([]);
});

test('"lines spare" and the fit readout are identical at every width', async ({ page }) => {
  const seen = [];
  for (const width of WIDTHS) {
    await open(page, width);
    const r = await readout(page);
    seen.push({ headline: r.headline, note: r.note, band: r.band, ruler: r.ruler });
  }
  expect(seen[0].note).toMatch(/^\d+ lines? spare on page \d$/);
  for (const r of seen) expect(r).toEqual(seen[0]);
  // The sheet's own figures agree with the readout taken from the API.
  const n = seen[0].note!.split(' ')[0];
  expect(seen[0].band).toBe(`${n} lines spare`);
  expect(seen[0].ruler).toBe(`${n} spare`);
});

test('pages cap at 820px, spreads appear when pages fit, content caps at 3600px', async ({ page }) => {
  await open(page, 1440);
  expect((await readout(page)).pages).toBe(2);
  await expect(page.locator('.pages')).toHaveAttribute('data-view', 'single');
  await open(page, 2560);
  await expect(page.locator('.pages')).toHaveAttribute('data-view', 'spread');
  await expect(page.locator('.inspector')).toBeVisible();
  await expect(page.locator('.inspector h2')).toHaveText(['Checks', 'Tailoring: how this CV differs from your profile', 'Profile changes', 'Cost and model']);
  await expect(page.getByRole('tab', { name: /^Additions/ })).toHaveCount(0);
  await open(page, 5120);
  const sizes = await page.evaluate(() => ({
    sheets: [...document.querySelectorAll('.pages .leaf .sheet')].map((s) => s.getBoundingClientRect().width),
    main: document.querySelector('main')!.getBoundingClientRect().width,
  }));
  for (const w of sizes.sheets) {
    expect(w).toBeLessThanOrEqual(821);
    expect(w).toBeGreaterThanOrEqual(519);
  }
  expect(sizes.main).toBeLessThanOrEqual(3600);
  await expect(page.locator('.pages')).toHaveAttribute('data-view', 'cvletter');
});

test('at 360px nothing is hidden: tabs and the document switch become 2x2 grids', async ({ page }) => {
  await open(page, 360);
  for (const name of [/^Additions/, /^Checks/, /^Tailoring/, /^Profile changes/]) await expect(page.getByRole('tab', { name })).toBeVisible();
  for (const name of ['CV', 'Cover letter', 'Portal answers', 'Cost and model']) await expect(page.getByRole('tab', { name, exact: true })).toBeVisible();
  const grids = await page.evaluate(() => [getComputedStyle(document.querySelector('.src .tabs')!).display, getComputedStyle(document.querySelector('.doc-switch')!).display]);
  expect(grids).toEqual(['grid', 'grid']);
  // Balloon ids still cross-reference without leader lines.
  await expect(page.locator('polyline')).toHaveCount(0);
  await expect(page.locator('.pages .leaf .cmark')).not.toHaveCount(0);
});

async function leaderErrors(page: Page) {
  return page.evaluate(() => {
    const bench = document.querySelector('.bench')!.getBoundingClientRect();
    const panel = document.querySelector('#claims')!.getBoundingClientRect();
    return [...document.querySelectorAll<SVGPolylineElement>('polyline[data-leader]')].map((line) => {
      const n = line.dataset.leader!;
      const pts = line.getAttribute('points')!.trim().split(/\s+/).map((p) => p.split(',').map(Number));
      const [x1, y1] = pts[0];
      const [x2, y2] = pts[pts.length - 1];
      const balloon = document.querySelector(`#claims [data-balloon="${n}"]`)!.getBoundingClientRect();
      const mark = document.querySelector(`.pages .leaf .cmark[data-claim="${n}"]`)!.getBoundingClientRect();
      return {
        n,
        start: Math.max(Math.abs(x1 - (panel.right - bench.left)), Math.abs(y1 - (balloon.top + balloon.height / 2 - bench.top))),
        end: Math.max(Math.abs(x2 - (mark.left - bench.left)), Math.abs(y2 - (mark.top + mark.height / 2 - bench.top))),
      };
    });
  });
}

test('leader endpoints sit within 2px of the balloon and the mark, and follow a resize', async ({ page }) => {
  for (const width of [1440, 2560, 1100]) {
    await open(page, width);
    const errors = await leaderErrors(page);
    expect(errors.length, `leaders at ${width}px`).toBeGreaterThanOrEqual(3);
    for (const e of errors) {
      expect(e.start, `S${e.n} start at ${width}px`).toBeLessThanOrEqual(2);
      expect(e.end, `S${e.n} end at ${width}px`).toBeLessThanOrEqual(2);
    }
  }
  // Resize without reloading: the lines are recomputed.
  await page.setViewportSize({ width: 1800, height: 1100 });
  await page.waitForTimeout(300);
  for (const e of await leaderErrors(page)) {
    expect(e.start).toBeLessThanOrEqual(2);
    expect(e.end).toBeLessThanOrEqual(2);
  }
  // Pending suggestions are dashed.
  await expect(page.locator('polyline[data-solid="false"]').first()).toHaveAttribute('stroke-dasharray', '4 3');
});

test('the library lists applications and each row links into its workspace', async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 900 });
  await page.goto('./#library');
  const link = page.getByRole('link', { name: 'Nordwind Analytics GmbH' });
  await expect(link).toHaveAttribute('href', `#workspace/${JOB}`);
  await expect(page.getByRole('link', { name: 'Contoso Metrics Ltd' })).toBeVisible();
  await link.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { level: 1, name: /at Nordwind Analytics GmbH/ })).toBeFocused();
  await expect(page).toHaveTitle('Workspace · Alex Sample · CV Tailor');
  await expect(page.getByRole('link', { name: 'Library', exact: true }).first()).toHaveAttribute('aria-current', 'page');
});

// Owner report: at 1680px (a MacBook at 90% browser zoom) the sheet ran underneath the Checks column. The page
// scale is decided in script from the width each column is expected to get, so the columns must keep to it.
test('the suggestions, the page and the Inspector never overlap at any width', async ({ page }) => {
  test.setTimeout(240_000);
  await page.emulateMedia({ colorScheme: 'light' });
  await page.setViewportSize({ width: 1680, height: 945 });
  await page.goto(`./#workspace/${JOB}`);
  await expect(page.locator('.pages .leaf').first()).toBeVisible();
  await page.evaluate(() => document.fonts.ready);

  const widths = new Set<number>([1344, 1512, 1680, 1890, 5120]);
  for (let w = 360; w <= 2600; w += 20) widths.add(w);
  // Fine sweeps around the zone breakpoints (1024 and 1600) and just past the four-zone start.
  for (let w = 1016; w <= 1032; w += 2) widths.add(w);
  for (let w = 1590; w <= 1610; w += 2) widths.add(w);
  for (let w = 1640; w <= 1720; w += 4) widths.add(w);

  const problems: string[] = [];
  for (const width of [...widths].sort((a, b) => a - b)) {
    await page.setViewportSize({ width, height: 945 });
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r)))));
    const m = await page.evaluate(() => {
      const box = (el: Element | null) => (el ? el.getBoundingClientRect() : null);
      const bench = document.querySelector('.bench')!;
      const pages = document.querySelector('.pages')!;
      // Everything the document zone paints: the leaves and what hangs off them (ruler, labels, markers).
      let left = Infinity;
      let right = -Infinity;
      for (const el of [pages, ...pages.querySelectorAll('.leaf, .leaf *')]) {
        const r = el.getBoundingClientRect();
        if (r.width === 0 && r.height === 0) continue;
        left = Math.min(left, r.left);
        right = Math.max(right, r.right);
      }
      const leaves = [...pages.querySelectorAll('.leaf')].map((l) => l.getBoundingClientRect());
      return {
        zone: bench.getAttribute('data-zone'),
        bench: box(bench)!,
        src: box(document.querySelector('.src'))!,
        insp: box(document.querySelector('.inspector')),
        sheetLeft: Math.min(...leaves.map((l) => l.left)),
        sheetRight: Math.max(...leaves.map((l) => l.right)),
        paintLeft: left,
        paintRight: right,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      };
    });
    const tol = 0.5;
    const bad: string[] = [];
    if (m.overflow > 0) bad.push(`sideways scroll +${m.overflow}`);
    if (m.zone !== 'one' && m.sheetLeft < m.src.right - tol) bad.push(`page starts at ${m.sheetLeft}, under the suggestions that end at ${m.src.right}`);
    if (m.zone !== 'one' && m.paintLeft < m.src.right - tol) bad.push(`document zone paints from ${m.paintLeft}, under the suggestions that end at ${m.src.right}`);
    if (m.insp) {
      if (m.sheetRight > m.insp.left + tol) bad.push(`page ends at ${m.sheetRight}, under the Inspector that starts at ${m.insp.left}`);
      if (m.paintRight > m.insp.left + tol) bad.push(`document zone paints to ${m.paintRight}, under the Inspector that starts at ${m.insp.left}`);
      if (m.src.right > m.insp.left + tol) bad.push('suggestions overlap the Inspector');
    }
    if (m.sheetRight > m.bench.right + tol) bad.push(`page ends at ${m.sheetRight}, past the workspace edge ${m.bench.right}`);
    if (bad.length) problems.push(`${width}px (${m.zone}): ${bad.join('; ')}`);
  }
  expect(problems, 'widths where the columns overlap or the page is clipped').toEqual([]);
});
