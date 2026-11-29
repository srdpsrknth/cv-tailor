import { describe, expect, it } from 'vitest';
import { hiddenSegments, shouldStack } from '../../src/lib/fit';
import { pageTitle, parseHash } from '../../src/lib/routes';

describe('shouldStack', () => {
  it('stacks only when the nav content is wider than its box', () => {
    expect(shouldStack(500, 500)).toBe(false);
    expect(shouldStack(501, 500)).toBe(false); // sub-pixel tolerance
    expect(shouldStack(540, 500)).toBe(true);
  });
});

describe('hiddenSegments', () => {
  const segments = [
    { id: 'stage', priority: 3, width: 100 },
    { id: 'pages', priority: 1, width: 100 },
    { id: 'spare', priority: 2, width: 100 },
    { id: 'month', priority: 6, width: 100 },
    { id: 'keys', priority: 0, width: 100 },
  ];

  it('hides nothing when everything fits', () => {
    expect(hiddenSegments(segments, 500).size).toBe(0);
  });

  it('drops the highest priority number first', () => {
    expect([...hiddenSegments(segments, 400)]).toEqual(['month']);
    expect([...hiddenSegments(segments, 300)]).toEqual(['month', 'stage']);
  });

  it('never hides the shortcuts segment, however narrow', () => {
    const hidden = hiddenSegments(segments, 10);
    expect(hidden.has('keys')).toBe(false);
    expect(hidden.size).toBe(4);
  });
});

describe('routes', () => {
  it('parses hashes with or without a slash and defaults to the Desk', () => {
    expect(parseHash('')).toBe('desk');
    expect(parseHash('#library')).toBe('library');
    expect(parseHash('#/settings')).toBe('settings');
    expect(parseHash('#/new/extra')).toBe('new');
  });

  it('returns null for an unknown screen', () => {
    expect(parseHash('#nope')).toBeNull();
  });

  it('builds the page title with the candidate', () => {
    expect(pageTitle('Library', 'Mira Okafor')).toBe('Library · Mira Okafor · CV Tailor');
    expect(pageTitle('Library', null)).toBe('Library · CV Tailor');
  });
});
