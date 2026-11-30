/**
 * Pure layout decisions for the header and the status line. The DOM measuring
 * lives in the components; these functions only decide.
 */

/** The nav is "overflowing" when its content is wider than the box it sits in. */
export function shouldStack(navScrollWidth: number, navClientWidth: number): boolean {
  return navScrollWidth > navClientWidth + 1;
}

export interface Segment {
  id: string;
  /** 0 is never hidden. A larger number is dropped earlier. */
  priority: number;
  width: number;
}

/**
 * Which status-line segments to hide so the rest fit in `available` pixels.
 * Drops the highest priority number first; priority 0 always stays.
 */
export function hiddenSegments(segments: Segment[], available: number): Set<string> {
  const hidden = new Set<string>();
  let total = segments.reduce((sum, s) => sum + s.width, 0);
  const dropOrder = segments.filter((s) => s.priority > 0).sort((a, b) => b.priority - a.priority);
  for (const segment of dropOrder) {
    if (total <= available + 1) break;
    hidden.add(segment.id);
    total -= segment.width;
  }
  return hidden;
}
