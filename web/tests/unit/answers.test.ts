import { describe, expect, it } from 'vitest';
import {
  applyDrafts, conflictHelp, drafting, emptyRow, keptKey, measure, parseFacts, persisted, questionStatus,
  readKept, rowFromQuestion, savePayload, saveProblem, toQuestion, useSuggestion, writeKept, type Row,
} from '../../src/lib/answers';
import { counterLabel, counterState } from '../../src/lib/counter';

const row = (over: Partial<Row> = {}): Row => ({ ...emptyRow('q1'), text: 'Why us?', ...over });

describe('answer rows and what a save stores', () => {
  it('turns facts typed one per line into a list and back into the stored question', () => {
    expect(parseFacts(' a \n\n b\r\n')).toEqual(['a', 'b']);
    const q = toQuestion(row({ factsText: 'x\ny', max_characters: 300, text: '  Why us?  ' }));
    expect(q).toMatchObject({ id: 'q1', text: 'Why us?', confirmed_facts: ['x', 'y'], max_characters: 300, manual_only: false });
    expect('answer' in q).toBe(false);
  });

  it('only a change a save would store counts as unsaved', () => {
    const a = row({ answer: 'x' });
    expect(persisted([a], [])).toBe(persisted([{ ...a, include: false, suggestion: 'draft', evidence: [] }], []));
    expect(persisted([a], [])).not.toBe(persisted([{ ...a, answer: 'xy' }], []));
    expect(persisted([a], [])).not.toBe(persisted([a], [{ url: 'https://example.com', snippet: 's' }]));
  });

  it('the payload carries expected_revision, every answer and the sources', () => {
    const payload = savePayload([row({ answer: 'A' })], [{ url: 'https://e.com', snippet: 's' }], 'r7');
    expect(payload).toMatchObject({ expected_revision: 'r7', answers: { q1: 'A' }, public_sources: [{ url: 'https://e.com' }] });
    expect(savePayload([], [], null).expected_revision).toBeNull();
  });

  it('a question without text cannot be saved', () => {
    expect(saveProblem([row(), row({ id: 'q2', text: '  ' })])).toMatch(/^Question 2 has no text/);
    expect(saveProblem([row()])).toBeNull();
  });
});

describe('limits and the list status', () => {
  it('measures characters and words against the limits the question carries', () => {
    expect(measure(row({ answer: 'one two three', max_words: 2 }))).toMatchObject({ words: 3, overWords: 1, over: true });
    expect(measure(row({ answer: 'abcdef', max_characters: 4 }))).toMatchObject({ overCharacters: 2, over: true });
    expect(measure(row({ answer: 'ok', max_characters: 4, max_words: 5 })).over).toBe(false);
    expect(measure(row({ answer: '' })).words).toBe(0);
  });

  it('the shared counter words a word limit and reads "over by N"', () => {
    expect(counterLabel(counterState('one two three', 2, 'words'))).toBe('3 / 2 words, over by 1');
    expect(counterLabel(counterState('abc', 5))).toBe('3 / 5');
  });

  it('marks manual, over-limit, needs-facts and drafted questions in the list', () => {
    expect(questionStatus(row({ manual_only: true }))).toBe('manual');
    expect(questionStatus(row({ answer: 'toolong', max_characters: 3 }))).toBe('over');
    expect(questionStatus(row({ suggestion: 'd', answer: 'mine' }))).toBe('new_draft');
    expect(questionStatus(row({ draft: { status: 'needs_facts', message: '', missing_facts: ['f'], characters: 0, words: 0 } }))).toBe('needs_facts');
    expect(questionStatus(row({ answer: 'ok' }))).toBe('answered');
    expect(questionStatus(row())).toBe('empty');
  });
});

describe('drafts never overwrite typed text', () => {
  const batch = (text: string) => ({
    drafts: [{ question_id: 'q1', status: 'drafted', text, evidence_ids: ['e1'], missing_facts: [], characters: text.length, words: 2, message: '' }],
    evidence: [{ id: 'e1', source: 'posting', text: 'From the posting' }],
    warnings: [],
  });

  it('fills an empty answer', () => {
    const [r] = applyDrafts([row()], batch('Drafted answer'));
    expect(r.answer).toBe('Drafted answer');
    expect(r.suggestion).toBeNull();
    expect(r.evidence).toEqual([{ id: 'e1', source: 'posting', text: 'From the posting' }]);
  });

  it('keeps typed text and holds the draft until "Use this draft"', () => {
    const [r] = applyDrafts([row({ answer: 'My words' })], batch('Drafted answer'));
    expect(r.answer).toBe('My words');
    expect(r.suggestion).toBe('Drafted answer');
    expect(useSuggestion(r)).toMatchObject({ answer: 'Drafted answer', suggestion: null });
  });

  it('a needs-facts result changes nothing typed and lists the missing facts', () => {
    const [r] = applyDrafts([row({ answer: 'mine' })], {
      drafts: [{ question_id: 'q1', status: 'needs_facts', text: '', evidence_ids: [], missing_facts: ['Where you live'], characters: 0, words: 0, message: '' }],
      evidence: [], warnings: [],
    });
    expect(r).toMatchObject({ answer: 'mine', suggestion: null });
    expect(r.draft?.missing_facts).toEqual(['Where you live']);
  });

  it('only included, non-manual questions with text are drafted', () => {
    const rows = [row(), row({ id: 'q2', manual_only: true }), row({ id: 'q3', include: false }), row({ id: 'q4', text: ' ' })];
    expect(drafting(rows).map((r) => r.id)).toEqual(['q1']);
    expect(rowFromQuestion({ id: 'm', text: 'Salary?', manual_only: true }).include).toBe(false);
  });
});

describe('conflict wording', () => {
  it('names each blocking state and says what to do', () => {
    expect(conflictHelp('A sync conflict copy exists in answer history. Recover the competing edits before saving.').kind).toBe('sync');
    expect(conflictHelp('Answer edits diverged. Both histories are preserved.').kind).toBe('diverged');
    expect(conflictHelp('Answer history is incomplete or still syncing. Wait for the missing revisions before saving.').kind).toBe('incomplete');
    expect(conflictHelp('A saved answer revision could not be read. Recover it before saving.').kind).toBe('unreadable');
    expect(conflictHelp('Saved answers changed since you opened them. Reload the latest revision before saving.').kind).toBe('stale');
    for (const message of ['sync conflict', 'diverged', 'incomplete', 'changed since']) {
      expect(conflictHelp(message).steps).toMatch(/typed text stays in this browser/);
    }
  });
});

describe('browser storage never throws', () => {
  const broken = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('full'); }, removeItem: () => { throw new Error('x'); } };
  it('reads and writes safely when storage is blocked or missing', () => {
    expect(readKept(broken, 'k')).toBeNull();
    expect(readKept(null, 'k')).toBeNull();
    expect(writeKept(broken, 'k', { v: 1, base: null, at: '', snapshot: { rows: [], sources: [] } })).toBe(false);
    expect(writeKept(null, 'k', { v: 1, base: null, at: '', snapshot: { rows: [], sources: [] } })).toBe(false);
  });
  it('ignores damaged values and scopes the key to the profile and application', () => {
    const store = { getItem: () => '{"v":2}' };
    expect(readKept(store, 'k')).toBeNull();
    expect(readKept({ getItem: () => 'not json' }, 'k')).toBeNull();
    expect(keptKey('a', 'j')).not.toBe(keptKey('b', 'j'));
  });
});
