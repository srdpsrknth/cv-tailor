import { describe, expect, it } from 'vitest';
import {
  autoView,
  availableViews,
  documentWidth,
  fits,
  hasLeaders,
  leaderPoints,
  LEAF_WIDTH,
  pageScale,
  sheetCount,
  zoneFor,
} from '../../src/lib/zones';

describe('workspace zones (DESIGN_SYSTEM.md, Layout)', () => {
  it('switches at 720, 1024 and 1600', () => {
    expect([360, 719, 720, 1023, 1024, 1599, 1600, 5120].map((w) => zoneFor(w))).toEqual(
      ['one', 'one', 'two', 'two', 'three', 'three', 'four', 'four'],
    );
  });

  it('keeps two zones when the suggestions column would be under 340px', () => {
    expect(zoneFor(1100, 320)).toBe('two');
    expect(zoneFor(1100, 340)).toBe('three');
  });

  it('draws leader lines only where the gutter exists', () => {
    expect(['one', 'two', 'three', 'four'].map((z) => hasLeaders(z as never))).toEqual([false, false, true, true]);
  });

  it('caps a page at 820px and never lets it fall under 520px in a spread', () => {
    expect(pageScale(10_000, 1) * 600).toBeCloseTo(820, 5);
    expect(fits(2 * 520 / 600 * LEAF_WIDTH + 8 + 24, 2)).toBe(true);
    expect(fits(2 * 519 / 600 * LEAF_WIDTH + 8 + 24, 2)).toBe(false);
    // A narrow phone still gets one whole page, scaled down.
    expect(pageScale(328, 1)).toBeCloseTo((328 - 8) / LEAF_WIDTH, 6);
  });

  it('offers a spread only for two-page CVs that fit, and CV + letter from 3000px', () => {
    expect(availableViews(900, 2, true)).toEqual(['single']);
    expect(availableViews(1700, 2, true)).toEqual(['single', 'spread']);
    expect(availableViews(1700, 1, true)).toEqual(['single', 'cvletter']);
    expect(availableViews(2600, 2, true)).toEqual(['single', 'spread', 'cvletter']);
    expect(autoView(2560, 1700, 2, true)).toBe('spread');
    expect(autoView(2999, 2600, 2, true)).toBe('spread');
    expect(autoView(3400, 2600, 2, true)).toBe('cvletter');
    expect(sheetCount('cvletter', 2)).toBe(3);
  });

  it('measures the document zone per layout', () => {
    expect(documentWidth('one', 600, 600)).toBe(600);
    expect(documentWidth('two', 900, 306)).toBe(570);
    expect(documentWidth('three', 1400, 380)).toBe(964);
    expect(documentWidth('four', 2000, 380)).toBe(2000 - 380 - 56 - 360 - 24);
  });
});

describe('leader geometry', () => {
  const balloon = { left: 20, top: 100, right: 52, bottom: 132 };
  const gutter = { left: 380, top: 0, right: 436, bottom: 2000 };
  const page1 = { left: 444, top: 80, right: 1000, bottom: 800 };

  it('runs from the panel edge to the mark, bending only in the gutter', () => {
    const mark = { left: 470, top: 300, right: 496, bottom: 326 };
    const pts = leaderPoints(balloon, 380, gutter, mark, page1, page1);
    expect(pts[0]).toEqual([380, 116]);
    expect(pts[pts.length - 1]).toEqual([470, 313]);
    for (const [x] of pts.slice(1, -1)) expect(x).toBeGreaterThanOrEqual(gutter.left);
    expect(pts[2][0]).toBeLessThanOrEqual(gutter.right);
  });

  it('routes above the pages to a mark on the second page of a spread', () => {
    const page2 = { left: 1024, top: 80, right: 1580, bottom: 800 };
    const mark = { left: 1050, top: 200, right: 1076, bottom: 226 };
    const pts = leaderPoints(balloon, 380, gutter, mark, page1, page2);
    expect(pts).toHaveLength(6);
    expect(pts[2][1]).toBeLessThan(page1.top);
    expect(pts[3][0]).toBeLessThan(page2.left);
    expect(pts[3][0]).toBeGreaterThan(page1.right);
    expect(pts[5]).toEqual([1050, 213]);
  });
});
