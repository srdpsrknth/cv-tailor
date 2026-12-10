import { describe, expect, it } from 'vitest';
import type { Desk, SyncConflict } from '../../src/api/generated';
import { baseName, choiceFor, conflictLine, keepLabel, resolvedLine, timeLabel } from '../../src/lib/conflicts';
import { buildNeeds } from '../../src/lib/desk';
import { mergeRows } from '../../src/lib/library';

const content: SyncConflict = {
  file: 'source/content.json', copy_file: 'source/content-DESKTOP-AB12CD3.json', label: 'CV and cover letter content',
  device: 'DESKTOP-AB12CD3', file_modified: '2026-12-09T12:00:00+00:00', copy_modified: '2026-12-09T12:30:00+00:00',
};
const numbered: SyncConflict = {
  file: 'Analyst_CV.pdf', copy_file: 'Analyst_CV (1).pdf', label: 'Document', device: null,
  file_modified: null, copy_modified: '2026-12-09T12:30:00+00:00',
};

describe('sync conflict wording (F4)', () => {
  it('names the file and both versions with their times', () => {
    const line = conflictLine(content);
    expect(line).toMatch(/^CV and cover letter content \(content\.json\): this version changed 9 Dec 2026, \d\d:\d\d; /);
    expect(line).toContain('the copy from DESKTOP-AB12CD3 (content-DESKTOP-AB12CD3.json) changed 9 Dec 2026');
  });

  it('says "the conflict copy" without a device and "unknown" for a missing file', () => {
    expect(conflictLine(numbered)).toBe(
      `Document (Analyst_CV.pdf): this version changed unknown; the conflict copy (Analyst_CV (1).pdf) changed ${timeLabel(numbered.copy_modified)}.`);
  });

  it('marks the version the server says is newer, and echoes both times in the choice', () => {
    const marked = { ...content, newer: 'copy' as const };
    expect(conflictLine(marked)).toMatch(/content-DESKTOP-AB12CD3\.json\) changed 9 Dec 2026, \d\d:\d\d \(newer\)\.$/);
    expect(keepLabel(marked, 'copy')).toBe('Keep the copy from DESKTOP-AB12CD3 (newer)');
    expect(keepLabel(marked, 'file')).toBe('Keep this version');
    expect(choiceFor(marked, 'file')).toEqual({
      file: content.file, copy_file: content.copy_file, keep: 'file',
      file_modified: content.file_modified, copy_modified: content.copy_modified,
    });
  });

  it('reports where the other version went', () => {
    expect(resolvedLine(choiceFor(content, 'copy'),
      { kept: content.file, backup: 'source/conflicts/20261210T093000Z-content.json', conflicts: [] }))
      .toBe('Kept the other device’s version of content.json. The other version was moved to source/conflicts/20261210T093000Z-content.json; nothing was deleted.');
    expect(resolvedLine({ file: 'profile.yaml', copy_file: 'profile-Mac.yaml', keep: 'copy', file_modified: null, copy_modified: null },
      { kept: 'profile.yaml', backup: null, conflicts: [] })).toBe('Kept the other device’s version of profile.yaml.');
    expect(baseName('a/b/c.json')).toBe('c.json');
  });

  it('puts a conflicted application on the Desk whatever else is listed', () => {
    const desk: Desk = {
      suggestions: [], stale: [], answers: [], setup: [],
      conflicts: [{ job_id: 'j1', company: 'Acme', title: 'Analyst', created_at: '2026-12-01T00:00:00Z', files: [content] }],
    };
    const [need] = buildNeeds(desk);
    expect(need.kind).toBe('conflict');
    expect(need.title).toBe('Sync conflict');
    expect(need.detail).toContain('Acme, Analyst. CV and cover letter content (content.json)');
  });

  it('carries the conflicts into the Library row, empty while health is loading', () => {
    const app = { job_id: 'j1', title: 'Analyst', created_at: '2026-12-01T00:00:00Z', date_source: 'recorded', status: 'Generated' };
    expect(mergeRows([app], null)[0].conflicts).toEqual([]);
    const health = [{ job_id: 'j1', health: 'current' as const, note: '', cv_page_limit: 2, letter_page_limit: 1, conflicts: [content] }];
    expect(mergeRows([app], health)[0].conflicts).toEqual([content]);
  });
});
