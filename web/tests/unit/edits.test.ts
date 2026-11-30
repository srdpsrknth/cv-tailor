import { describe, expect, it } from 'vitest';
import workspace from '../../src/api/fixtures/workspace.json';
import { buildSheet } from '../../src/lib/cvsheet';
import {
  bulletKey,
  cancelEdit,
  changeDraft,
  clean,
  commitEdit,
  discardEdits,
  editCount,
  initialEditState,
  letterKey,
  liveEdits,
  originalOf,
  payloadFor,
  revertEdit,
  revisionTime,
  startEdit,
  wordCount,
} from '../../src/lib/edits';

const content = workspace.detail.content as unknown as { cv: { experience: { bullets: string[]; projects: { bullets: string[] }[] }[] }; cover_letter: { paragraphs: string[] } };
const snapshot = workspace.detail.snapshot;
const first = content.cv.experience[0].bullets[0];
const LIMIT = 320;

describe('edit keys address the saved content', () => {
  it('finds the saved wording of a bullet, a project bullet and a paragraph', () => {
    expect(originalOf(content, bulletKey(0, 0))).toBe(first);
    expect(originalOf(content, bulletKey(0, 9, 0))).toBeNull();
    expect(originalOf(content, bulletKey(0, 0, 0))).toBe(content.cv.experience[0].projects[0].bullets[0]);
    expect(originalOf(content, letterKey(2))).toBe(content.cover_letter.paragraphs[2]);
    expect(originalOf(content, bulletKey(9, 0))).toBeNull();
    expect(originalOf(content, 'cv:e:0:b:99')).toBeNull();
  });

  it('drops an edit whose item is no longer in the saved content', () => {
    expect(liveEdits(content, { [bulletKey(0, 0)]: 'x', [bulletKey(9, 0)]: 'y' })).toEqual({ [bulletKey(0, 0)]: 'x' });
  });
});

describe('the render payload', () => {
  it('is null without edits', () => {
    expect(payloadFor(content, {})).toBeNull();
  });

  it('sends each changed list whole, with only the edited item replaced', () => {
    const payload = payloadFor(content, {
      [bulletKey(0, 1)]: 'New second bullet.',
      [bulletKey(0, 0, 0)]: 'New project bullet.',
      [letterKey(1)]: 'New letter paragraph.',
    }) as { cv: { experience: { bullets: string[]; projects: { bullets: string[] }[] }[] }; cover_letter: { paragraphs: string[] } };
    expect(payload.cv.experience).toHaveLength(content.cv.experience.length);
    expect(payload.cv.experience[0].bullets).toEqual([first, 'New second bullet.', content.cv.experience[0].bullets[2]]);
    expect(payload.cv.experience[0].projects[0].bullets[0]).toBe('New project bullet.');
    expect(payload.cv.experience[1]).toEqual(content.cv.experience[1]);
    expect(payload.cover_letter.paragraphs[1]).toBe('New letter paragraph.');
    expect(payload.cover_letter.paragraphs[0]).toBe(content.cover_letter.paragraphs[0]);
    // The saved content itself is untouched.
    expect(content.cv.experience[0].bullets[1]).not.toBe('New second bullet.');
  });

  it('leaves out documents that were not edited', () => {
    const payload = payloadFor(content, { [letterKey(0)]: 'Only the letter.' })!;
    expect(payload).not.toHaveProperty('cv');
    expect(payloadFor(content, { [bulletKey(0, 0)]: 'Only the CV.' })).not.toHaveProperty('cover_letter');
  });
});

describe('the edit state machine', () => {
  const open = (text = first) => startEdit(initialEditState(), bulletKey(0, 0), text);

  it('Enter keeps the edit with whitespace collapsed', () => {
    const typed = changeDraft(open(), '  Rewrote   the model\n in dbt. ');
    const { state, committed } = commitEdit(typed, first, LIMIT);
    expect(committed).toBe(true);
    expect(state.edits[bulletKey(0, 0)]).toBe('Rewrote the model in dbt.');
    expect(state.active).toBeNull();
    expect(state.returnFocus).toBe(bulletKey(0, 0)); // focus goes back to the bullet
  });

  it('Esc restores the wording the item had when editing began, not the typed text', () => {
    const typed = changeDraft(open(), 'Something I will not keep.');
    const after = cancelEdit(typed);
    expect(after.active).toBeNull();
    expect(editCount(after)).toBe(0);
    // Edited once, then edited again and cancelled: the first edit stays.
    const kept = commitEdit(changeDraft(open(), 'First edit.'), first, LIMIT).state;
    const again = startEdit(kept, bulletKey(0, 0), first);
    expect(again.active?.start).toBe('First edit.');
    expect(cancelEdit(changeDraft(again, 'Second edit.')).edits[bulletKey(0, 0)]).toBe('First edit.');
  });

  it('refuses an empty or over-long bullet, naming the limit it was given', () => {
    const empty = commitEdit(changeDraft(open(), '   '), first, LIMIT);
    expect(empty.committed).toBe(false);
    expect(empty.state.problem).toMatch(/empty/);
    expect(empty.state.active).not.toBeNull(); // stays open

    const long = commitEdit(changeDraft(open(), 'x'.repeat(LIMIT + 12)), first, LIMIT);
    expect(long.committed).toBe(false);
    expect(long.state.problem).toBe('Over by 12 characters. Shorten to 320.');
    // The limit is an input: a different server limit changes the answer.
    expect(commitEdit(changeDraft(open(), 'x'.repeat(LIMIT + 12)), first, null).committed).toBe(true);
  });

  it('editing back to the saved wording removes the edit', () => {
    const edited = commitEdit(changeDraft(open(), 'Changed.'), first, LIMIT).state;
    const back = commitEdit(changeDraft(startEdit(edited, bulletKey(0, 0), first), first), first, LIMIT).state;
    expect(editCount(back)).toBe(0);
  });

  it('revert and discard put the saved wording back', () => {
    const edited = commitEdit(changeDraft(open(), 'Changed.'), first, LIMIT).state;
    expect(editCount(revertEdit(edited, bulletKey(0, 0)))).toBe(0);
    expect(editCount(discardEdits())).toBe(0);
  });
});

describe('the sheet shows edits and marks them', () => {
  it('replaces the text, flags it as edited and keeps the saved wording', () => {
    const plain = buildSheet(workspace.detail.content, snapshot);
    const blocks = buildSheet(workspace.detail.content, snapshot, [], undefined, { [bulletKey(0, 0)]: 'Edited bullet.' });
    const edited = blocks.find((b) => b.kind === 'bullet' && b.edit?.key === bulletKey(0, 0));
    expect(edited).toMatchObject({ text: 'Edited bullet.', edit: { original: first, edited: true } });
    const same = plain.find((b) => b.kind === 'bullet' && b.edit?.key === bulletKey(0, 0));
    expect(same).toMatchObject({ text: first, edit: { edited: false } });
    expect(blocks).toHaveLength(plain.length);
  });

  it('keys follow the saved list even when a suggestion revision adds a bullet', () => {
    const inserts = [{ claim: 1, anchor: 'exp:northwind analytics gmbh', text: 'Added by a revision.', replaceAt: null }];
    const blocks = buildSheet(workspace.detail.content, snapshot, inserts, undefined, {});
    const added = blocks.find((b) => b.kind === 'bullet' && b.text === 'Added by a revision.');
    expect(added).toMatchObject({ claim: 1 });
    expect(added && 'edit' in added ? added.edit : undefined).toBeUndefined(); // not in content.json, so not editable
    expect(blocks.filter((b) => b.kind === 'bullet' && b.edit?.key === bulletKey(0, 2))).toHaveLength(1);
  });
});

describe('small helpers', () => {
  it('counts words the way the server does and cleans whitespace', () => {
    expect(wordCount(' one  two\nthree ')).toBe(3);
    expect(clean(' a \n b ')).toBe('a b');
  });

  it('reads a version time from its id', () => {
    expect(revisionTime('1795966150089000000-0123456789')?.getUTCFullYear()).toBe(2026);
    expect(revisionTime('nonsense')).toBeNull();
  });
});
