import { describe, expect, it } from 'vitest';
import workspace from '../../src/api/fixtures/workspace.json';
import type { ApplicationDetail } from '../../src/api/generated';
import { counterLabel, counterProblem, counterState } from '../../src/lib/counter';
import { anchorFor, anchorsIn, buildSheet, fold, targetItems, targetLabel } from '../../src/lib/cvsheet';
import { fitHeadline, fitNote, readFit } from '../../src/lib/sheetfit';

const detail = workspace.detail as unknown as ApplicationDetail;

describe('fit readout comes from the API', () => {
  it('reads pages, the server page limit and lines spare from the saved PDF report', () => {
    const fit = readFit(detail)!;
    expect(fit.pages).toBe(2);
    expect(fit.limit).toBe(2);
    expect(fit.pass).toBe(true);
    expect(fitHeadline(fit)).toBe('2 of 2 pages');
    // 176.37mm blank tail on page 2 at a 13.2pt pitch: 37 whole lines.
    expect(fit.linesSpare).toBe(37);
    expect(fitNote(fit)).toBe('37 lines spare on page 2');
  });

  it('uses the server\'s lines_spare and does no conversion of its own', () => {
    const changed = structuredClone(detail);
    const name = Object.keys(changed.document_quality!)[0];
    (changed.document_quality as Record<string, { lines_spare: number | null }>)[name].lines_spare = 5;
    expect(readFit(changed)!.linesSpare).toBe(5);
    (changed.document_quality as Record<string, { lines_spare: number | null }>)[name].lines_spare = null;
    expect(readFit(changed)!.linesSpare).toBeNull(); // the blank tail alone is never converted
  });

  it('reports over the limit without counting spare lines', () => {
    const over = structuredClone(detail);
    const name = Object.keys(over.document_quality!)[0];
    // The server reports no spare lines for a CV that is over its limit.
    Object.assign((over.document_quality as Record<string, object>)[name], { page_count: 3, lines_spare: null });
    const fit = readFit(over)!;
    expect(fit.pass).toBe(false);
    expect(fit.linesSpare).toBeNull();
    expect(fitHeadline(fit)).toBe('3 pages, over the 2-page limit');
  });

  it('has no limit of its own when the server sends none', () => {
    const bare = structuredClone(detail);
    const name = Object.keys(bare.document_quality!)[0];
    delete (bare.document_quality as Record<string, { page_limit?: number }>)[name].page_limit;
    expect(readFit(bare)!.limit).toBeNull();
    expect(fitHeadline(readFit(bare)!)).toBe('2 pages');
  });
});

describe('the sheet model from content.json', () => {
  const blocks = buildSheet(detail.content, detail.snapshot);

  it('has an anchor for every suggestion target', () => {
    const anchors = anchorsIn(blocks);
    for (const claim of workspace.claims) expect(anchors.has(anchorFor(claim.attach_to))).toBe(true);
  });

  it('matches skill categories however they are spelt', () => {
    expect(fold('core_analytics')).toBe(fold('Core Analytics'));
    expect(anchorFor({ type: 'skill', category: 'data_engineering' })).toBe('skill:data engineering');
  });

  it('draws approved wording where the revision put it', () => {
    const anchor = anchorFor(workspace.claims[0].attach_to);
    const added = buildSheet(detail.content, detail.snapshot, [{ claim: 1, anchor, text: 'New bullet.', replaceAt: null }]);
    const replaced = buildSheet(detail.content, detail.snapshot, [{ claim: 1, anchor, text: 'Replacement.', replaceAt: 0 }]);
    expect(added.filter((b) => b.kind === 'bullet').length).toBe(blocks.filter((b) => b.kind === 'bullet').length + 1);
    expect(replaced.filter((b) => b.kind === 'bullet').length).toBe(blocks.filter((b) => b.kind === 'bullet').length);
    expect(replaced.find((b) => b.kind === 'bullet' && b.claim === 1)).toMatchObject({ text: 'Replacement.' });
  });

  it('never leaves an empty heading and keeps the PDF section order', () => {
    const headings = blocks.filter((b) => b.kind === 'heading').map((b) => (b as { text: string }).text);
    expect(headings).toEqual(['Professional Experience', 'Projects', 'Education', 'Certifications', 'Skills', 'Languages']);
  });

  it('lists what the profile already has at a target', () => {
    expect(targetItems(detail.snapshot, { type: 'skill', category: 'collaboration' })).toContain('Git');
    expect(targetItems(detail.snapshot, { type: 'experience', company: 'Nobody Ltd' })).toEqual([]);
    expect(targetLabel("project 'A' at 'B'")).toBe('Project ‘A’ at ‘B’');
  });
});

describe('the shared counter', () => {
  it('states how far over the limit the text is', () => {
    expect(counterLabel(counterState('x'.repeat(332), 320))).toBe('332 / 320, over by 12');
    expect(counterProblem(counterState('x'.repeat(332), 320))).toBe('Over by 12 characters. Shorten to 320.');
    expect(counterProblem(counterState('fine', 320))).toBeNull();
    expect(counterLabel(counterState('x'.repeat(1200), 1600))).toBe('1,200 / 1,600');
  });
});
