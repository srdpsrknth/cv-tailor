/**
 * Workspace layout zones (DESIGN_SYSTEM.md, "Layout"). Pure decisions; components measure.
 *
 * These are presentation constants of the design system (tokens.css carries the same
 * numbers), not product limits: page counts, lines spare and word budgets always come
 * from the API.
 */

export type Zone = 'one' | 'two' | 'three' | 'four';
export type View = 'single' | 'spread' | 'cvletter';

/** Workspace widths at which each zone layout starts. */
export const ZONE_MIN = { two: 720, three: 1024, four: 1600 } as const;
/** The suggestions column must reach this before the leader gutter appears (--claims-min). */
export const CLAIMS_MIN = 340;
/** The fixed internal size of one sheet and its ruler, in CSS px before scaling. */
export const SHEET = { width: 600, height: 849, ruler: 64, gap: 24 } as const;
export const LEAF_WIDTH = SHEET.width + SHEET.ruler;
/** Page width limits (--page-min, --page-max). */
export const PAGE_MIN = 520;
export const PAGE_MAX = 820;
/** Workspace width from which CV + letter is offered automatically. */
export const CV_LETTER_MIN = 3000;

export function zoneFor(width: number, claimsColumn: number = Math.min(380, Math.max(340, width * 0.28))): Zone {
  if (width >= ZONE_MIN.four) return 'four';
  if (width >= ZONE_MIN.three && claimsColumn >= CLAIMS_MIN) return 'three';
  if (width >= ZONE_MIN.two) return 'two';
  return 'one';
}

/** Leader lines need the gutter, which exists from three zones up. */
export function hasLeaders(zone: Zone): boolean {
  return zone === 'three' || zone === 'four';
}

/** Scale factor for `n` sheets side by side in `avail` px, capped so a page never exceeds PAGE_MAX. */
export function pageScale(avail: number, n: number): number {
  const fit = (avail - 8 - (n - 1) * SHEET.gap) / (n * LEAF_WIDTH);
  return Math.max(0.1, Math.min(fit, PAGE_MAX / SHEET.width));
}

/** True when `n` sheets fit side by side with each page at least PAGE_MIN wide. */
export function fits(avail: number, n: number): boolean {
  return (avail - 8 - (n - 1) * SHEET.gap) / (n * LEAF_WIDTH) >= PAGE_MIN / SHEET.width - 1e-9;
}

/** Sheets shown for a view: the CV pages, plus the letter for "cvletter". */
export function sheetCount(view: View, cvPages: number): number {
  if (view === 'single') return 1;
  if (view === 'spread') return Math.min(cvPages, 2);
  return Math.min(cvPages, 2) + 1;
}

/** Views that fit the document zone; "single" always fits. */
export function availableViews(avail: number, cvPages: number, hasLetter: boolean): View[] {
  const views: View[] = ['single'];
  if (cvPages >= 2 && fits(avail, 2)) views.push('spread');
  if (hasLetter && fits(avail, sheetCount('cvletter', cvPages))) views.push('cvletter');
  return views;
}

/** The automatic view: a spread whenever pages fit at PAGE_MIN each; CV + letter from CV_LETTER_MIN. */
export function autoView(workspaceWidth: number, avail: number, cvPages: number, hasLetter: boolean): View {
  const views = availableViews(avail, cvPages, hasLetter);
  if (workspaceWidth >= CV_LETTER_MIN && views.includes('cvletter')) return 'cvletter';
  if (views.includes('spread')) return 'spread';
  return 'single';
}

/**
 * Width the document zone could use. In the four-zone layout a capped page leaves width over,
 * which the Inspector absorbs, so the decision uses the width before that hand-over.
 */
export function documentWidth(zone: Zone, benchWidth: number, sourceWidth: number): number {
  switch (zone) {
    case 'one':
      return benchWidth;
    case 'two':
      return benchWidth - sourceWidth - 24;
    case 'three':
      return benchWidth - sourceWidth - 56;
    case 'four':
      return benchWidth - sourceWidth - 56 - Math.min(Math.max(300, benchWidth * 0.18), 480) - 24;
  }
}

export interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/**
 * A leader from a card's balloon to its mark on the sheet, in coordinates relative to the
 * bench. It leaves the suggestions panel at its right edge, level with the balloon, bends
 * only inside the gutter, and ends at the mark's left edge, centred. For a mark on a later
 * page of a spread it runs above the pages and drops down the gap before that page, so it
 * never crosses page text.
 */
export function leaderPoints(balloon: Box, panelRight: number, gutter: Box, mark: Box, firstPage: Box, markPage: Box): [number, number][] {
  const y1 = (balloon.top + balloon.bottom) / 2;
  const y2 = (mark.top + mark.bottom) / 2;
  const x1 = panelRight;
  const x2 = mark.left;
  const g1 = Math.max(x1 + 8, gutter.left + 12);
  const g2 = gutter.right - 12;
  if (markPage.left > firstPage.right) {
    const yTop = firstPage.top - 6;
    const xGap = markPage.left - 12;
    return [[x1, y1], [g1, y1], [g2, yTop], [xGap, yTop], [xGap, y2], [x2, y2]];
  }
  return [[x1, y1], [g1, y1], [g2, y2], [x2, y2]];
}
