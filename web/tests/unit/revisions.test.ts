import { describe, expect, it } from 'vitest';
import type { RevisionEntry } from '../../src/api/generated';
import { createMockApi } from '../../src/api/mock';
import {
  bannerText,
  idOfToken,
  letterChanged,
  optionLabel,
  originalBannerText,
  pagesHeadline,
  pdfToken,
  shownRevision,
} from '../../src/lib/revisions';
import { WorkspaceStore } from '../../src/lib/workspace.svelte';

const JOB = '20261127_nordwind_analytics';
const NEWEST: RevisionEntry = { id: '1764511380000000000-bbbbbbbbbb', kind: 'claim', number: 2, label: 'with-S1', claim: 1, pages: 2, saved_at: '2025-11-30T14:03:00+00:00', files: [], parent: '1764500000000000000-aaaaaaaaaa', parent_number: 1, summary: 'Added S1 to the CV' };
const OLDER: RevisionEntry = { id: '1764500000000000000-aaaaaaaaaa', kind: 'render', number: 1, label: 'edited', claim: null, pages: 2, saved_at: '2025-11-30T11:00:00+00:00', files: [], parent: null, parent_number: null, summary: 'Edited CV wording' };
const TIMELINE = [NEWEST, OLDER];

describe('which version the workspace shows', () => {
  it('follows the newest revision by default, and the original draft or another revision when chosen', () => {
    expect(shownRevision(TIMELINE, 'auto')).toBe(NEWEST);
    expect(shownRevision(TIMELINE, 'original')).toBeNull();
    expect(shownRevision(TIMELINE, OLDER.id)).toBe(OLDER);
    expect(shownRevision(TIMELINE, 'unknown-id')).toBe(NEWEST);
    expect(shownRevision([], 'auto')).toBeNull();
  });

  it('labels the newest "(latest)" with the server number and kind, and keeps the original draft apart', () => {
    expect(optionLabel(TIMELINE, NEWEST)).toMatch(/^Version 2, with S1, 30 Nov \d\d:\d\d \(latest\)$/);
    expect(optionLabel(TIMELINE, OLDER)).toMatch(/^Version 1, edited, 30 Nov \d\d:\d\d$/);
    expect(bannerText(TIMELINE, NEWEST)).toMatch(/^You are on version 2 \(the latest, with S1\), saved 30 Nov \d\d:\d\d, built on version 1\.$/);
    expect(bannerText(TIMELINE, OLDER)).toMatch(/^You are viewing version 1 \(edited\), saved 30 Nov \d\d:\d\d, built on the original draft\. It is read-only\.$/);
    expect(bannerText(TIMELINE, OLDER, 'cv', 'branch')).toMatch(/^You are editing version 1 \(edited\), .+ It is not the latest version: saving makes version 3, built on version 1, and that becomes the latest\.$/);
    expect(bannerText(TIMELINE, OLDER, 'letter')).toMatch(/^The cover letter is from version 1 \(edited\), saved /);
    expect(originalBannerText(TIMELINE)).toBe('You are viewing the original draft. It is read-only and never changes. Version 2 (with S1) is the latest.');
    expect(originalBannerText(TIMELINE, true)).toBe('You are editing the original draft. Saving makes version 3, built on the original draft, and that becomes the latest.');
  });

  it('keeps the PDF select values the existing options used', () => {
    expect(pdfToken(NEWEST)).toBe(NEWEST.id);
    expect(pdfToken(OLDER)).toBe(`render:${OLDER.id}`);
    expect(pdfToken({ ...OLDER, kind: 'restore' })).toBe(`render:${OLDER.id}`);
    expect(pdfToken(null)).toBe('original');
    expect([NEWEST, OLDER, null].map((r) => idOfToken(pdfToken(r)))).toEqual([NEWEST.id, OLDER.id, null]);
  });

  it('states pages against the limit the server gave', () => {
    expect(pagesHeadline(2, 2)).toBe('2 of 2 pages');
    expect(pagesHeadline(3, 2)).toBe('3 pages, over the 2-page limit');
    expect(pagesHeadline(1, null)).toBe('1 page');
  });

  it('notices a changed letter only when its paragraphs differ', () => {
    const a = { cover_letter: { paragraphs: ['One', 'Two'] } };
    expect(letterChanged(a, { cover_letter: { paragraphs: ['One', 'Two'] }, cv: {} })).toBe(false);
    expect(letterChanged(a, { cover_letter: { paragraphs: ['One', 'Two edited'] } })).toBe(true);
  });
});

describe('the workspace store shows the newest revision', () => {
  function api(timeline: RevisionEntry[]) {
    const real = createMockApi();
    const requested: string[] = [];
    real.revisionTimeline = async () => ({ folder: 'Revisions', revisions: timeline });
    real.revisionContent = async (p, j, id) => {
      requested.push(id);
      const detail = await real.getApplication(p, j);
      const content = JSON.parse(JSON.stringify(detail.content)) as { cv: { experience: { bullets: string[] }[] }; cover_letter: { paragraphs: string[] } };
      content.cv.experience[0].bullets[0] = 'Revised wording that only the revision holds.';
      content.cover_letter.paragraphs[0] = 'A revised opening paragraph.';
      return { content, snapshot: detail.snapshot as Record<string, unknown> };
    };
    return { real, requested };
  }
  const texts = (store: WorkspaceStore) => store.blocks.flatMap((b) => ('text' in b ? [b.text] : []));

  it('loads the newest revision before the sheet draws, and keeps the original reachable (read-only)', async () => {
    const { real, requested } = api(TIMELINE);
    const store = new WorkspaceStore(real, 'analyst_a', JOB);
    await store.load();
    expect(store.shownEntry).toEqual(NEWEST);
    expect(requested).toEqual([NEWEST.id]);
    expect(store.showingRevision).toBe(true);
    expect(store.editable).toBe(true); // the latest version is the one edited
    expect(texts(store)).toContain('Revised wording that only the revision holds.');
    expect((store.viewContent as { cover_letter: { paragraphs: string[] } }).cover_letter.paragraphs[0]).toBe('A revised opening paragraph.');

    store.select('original');
    expect(store.showingRevision).toBe(false);
    expect(store.editable).toBe(false); // the original draft is read-only while revisions exist
    expect(texts(store)).not.toContain('Revised wording that only the revision holds.');
    store.select(OLDER.id);
    await new Promise((r) => setTimeout(r, 0));
    expect(store.shownEntry).toEqual(OLDER);
    expect(store.editable).toBe(false);
    expect(requested).toEqual([NEWEST.id, OLDER.id]);
    store.select('auto');
    expect(store.shownEntry).toEqual(NEWEST);
    expect(requested).toHaveLength(2); // already fetched
  });

  it('shows the original draft when no revision exists, as before', async () => {
    const { real, requested } = api([]);
    const store = new WorkspaceStore(real, 'analyst_a', JOB);
    await store.load();
    expect(store.shownEntry).toBeNull();
    expect(store.showingRevision).toBe(false);
    expect(requested).toEqual([]);
  });

  it('falls back to the original draft and says why when a revision cannot be opened', async () => {
    const { real } = api(TIMELINE);
    real.revisionContent = async () => { throw new Error('The revision could not be found.'); };
    const store = new WorkspaceStore(real, 'analyst_a', JOB);
    await store.load();
    expect(store.showingRevision).toBe(false);
    expect(store.revisionError).toBe('Version 2 could not be opened: The revision could not be found.');
  });

  it('keeps the original draft when the server has no revision list (an older server)', async () => {
    const { real } = api(TIMELINE);
    real.revisionTimeline = async () => { throw new Error('404'); };
    const store = new WorkspaceStore(real, 'analyst_a', JOB);
    await store.load();
    expect(store.timeline).toEqual([]);
    expect(store.showingRevision).toBe(false);
  });
});
