import { describe, expect, it } from 'vitest';
import type { Claim } from '../../src/api/generated';
import {
  announcement,
  editsFor,
  focusAfter,
  initialCard,
  keyEvent,
  progress,
  reduce,
  type CardEvent,
  type CardState,
  type Phase,
} from '../../src/lib/suggestions';

const claim: Claim = {
  number: 1,
  requirement: 'dbt tests and CI on every merge',
  proposed_text: 'Added dbt tests and a CI check that runs on every merge.',
  attach_to: { type: 'experience', company: 'Northwind Analytics GmbH' },
  rationale: 'Not in the profile.',
  status: 'pending',
  target_label: "experience 'Northwind Analytics GmbH'",
  cv_text_limit: 60,
  profile_entry_limit: 80,
};
const limits = { profile: 80, cv: 60 };
const plan = { changes: ['#1: add …'], approach: 'targeted-insert', warnings: [], skipped: [] };

function run(events: CardEvent[], start: CardState = initialCard(claim)): CardState {
  return events.reduce((card, event) => reduce(card, event, limits), start);
}

const toProfile: CardEvent[] = [{ type: 'confirm' }, { type: 'plan-ok', plan }, { type: 'accept' }, { type: 'accept-ok', backup: 'profile.backup-1.yaml' }];

describe('suggestion review: the two approvals', () => {
  it('walks pending → confirm (plan) → profile → CV options → revision', () => {
    const phases: Phase[] = [];
    let card = initialCard(claim);
    const events: CardEvent[] = [
      ...toProfile,
      { type: 'use' },
      { type: 'cv-ok', sourceId: 'src-1', entries: ['Existing bullet'] },
      { type: 'placement', value: 'add' },
      { type: 'approve' },
      { type: 'approve-ok', revision: 'rev-1' },
    ];
    for (const event of events) {
      card = reduce(card, event, limits);
      phases.push(card.phase);
    }
    expect(phases).toEqual(['planning', 'confirming', 'accepting', 'inprofile', 'cv-loading', 'cvedit', 'cvedit', 'cv-saving', 'incv']);
    expect(card.backup).toBe('profile.backup-1.yaml');
    expect(card.revision).toBe('rev-1');
  });

  it('never reaches a CV revision without the profile approval first', () => {
    for (const event of [{ type: 'use' }, { type: 'approve' }, { type: 'approve-ok', revision: 'x' }, { type: 'cv-ok', sourceId: 's', entries: [] }] as CardEvent[]) {
      expect(run([event]).phase).toBe('pending');
    }
    // The profile accept alone never produces a revision.
    expect(run(toProfile).phase).toBe('inprofile');
    expect(run(toProfile).revision).toBeNull();
  });

  it('accepts only from a shown plan that would change the profile', () => {
    expect(run([{ type: 'accept' }]).phase).toBe('pending');
    const nothing = run([{ type: 'confirm' }, { type: 'plan-ok', plan: { ...plan, changes: [], skipped: ['already states this'] } }, { type: 'accept' }]);
    expect(nothing.phase).toBe('confirming');
  });

  it('pre-selects nothing: placement must be chosen when there is something to replace', () => {
    const editing = run([...toProfile, { type: 'use' }, { type: 'cv-ok', sourceId: 's', entries: ['A', 'B'] }]);
    expect(editing.placement).toBeNull();
    const refused = reduce(editing, { type: 'approve' }, limits);
    expect(refused.phase).toBe('cvedit');
    expect(refused.errorField).toBe('placement');
    const replace = run([{ type: 'placement', value: 'replace' }, { type: 'approve' }], editing);
    expect(replace.error).toBe('Choose the item to replace.');
    const ok = run([{ type: 'replace-at', index: 1 }, { type: 'approve' }], replace);
    expect(ok.phase).toBe('cv-saving');
    expect(ok.replaceAt).toBe(1);
  });

  it('with nothing to replace, the only placement is add', () => {
    const editing = run([...toProfile, { type: 'use' }, { type: 'cv-ok', sourceId: 's', entries: [] }]);
    expect(editing.placement).toBe('add');
  });

  it('keeps the phase and explains when CV wording is over the API limit', () => {
    const editing = run([...toProfile, { type: 'use' }, { type: 'cv-ok', sourceId: 's', entries: [] }, { type: 'cv-draft', text: 'x'.repeat(72) }]);
    const refused = reduce(editing, { type: 'approve' }, limits);
    expect(refused.phase).toBe('cvedit');
    expect(refused.error).toBe('Over by 12 characters. Shorten to 60.');
    expect(refused.errorField).toBe('cv');
  });

  it('a failed save returns to the editor with the server message', () => {
    const saving = run([...toProfile, { type: 'use' }, { type: 'cv-ok', sourceId: 's', entries: [] }, { type: 'approve' }]);
    const failed = reduce(saving, { type: 'approve-failed', message: 'The saved CV changed.' }, limits);
    expect(failed.phase).toBe('cvedit');
    expect(failed.error).toBe('The saved CV changed.');
  });
});

describe('suggestion review: edit, dismiss, restore, undo', () => {
  it('edits the profile wording and refuses empty or over-limit text', () => {
    const editing = run([{ type: 'edit' }]);
    expect(editing.phase).toBe('editing');
    const empty = run([{ type: 'draft', text: '  ' }, { type: 'save-edit' }], editing);
    expect(empty.phase).toBe('editing');
    expect(empty.errorField).toBe('draft');
    const long = run([{ type: 'draft', text: 'y'.repeat(81) }, { type: 'save-edit' }], editing);
    expect(long.error).toBe('Over by 1 character. Shorten to 80.');
    const saved = run([{ type: 'draft', text: 'Ran dbt tests in CI. ' }, { type: 'save-edit' }], editing);
    expect(saved.phase).toBe('pending');
    expect(saved.wording).toBe('Ran dbt tests in CI.');
    expect(editsFor(claim, saved)).toEqual({ '1': 'Ran dbt tests in CI.' });
    expect(editsFor(claim, initialCard(claim))).toBeNull();
  });

  it('Esc (cancel) backs out of every step without changing anything', () => {
    expect(run([{ type: 'edit' }, { type: 'draft', text: 'changed' }, { type: 'cancel' }]).wording).toBe(claim.proposed_text);
    expect(run([{ type: 'confirm' }, { type: 'plan-ok', plan }, { type: 'cancel' }]).phase).toBe('pending');
    expect(run([...toProfile, { type: 'undo' }, { type: 'cancel' }]).phase).toBe('inprofile');
    expect(run([...toProfile, { type: 'use' }, { type: 'cv-ok', sourceId: 's', entries: [] }, { type: 'cancel' }]).phase).toBe('inprofile');
  });

  it('dismisses and restores', () => {
    const dismissed = run([{ type: 'dismiss' }]);
    expect(dismissed.phase).toBe('dismissed');
    expect(reduce(dismissed, { type: 'confirm' }, limits)).toBe(dismissed);
    expect(run([{ type: 'restore' }], dismissed).phase).toBe('pending');
  });

  it('undo asks first, names the backup, and keeps the entry when the server refuses', () => {
    const asking = run([...toProfile, { type: 'undo' }]);
    expect(asking.phase).toBe('undo-confirm');
    expect(announcement(run(toProfile), asking)).toContain('profile.backup-1.yaml');
    const refused = run([{ type: 'undo-go' }, { type: 'undo-failed', message: 'Undo is not available in the app yet.' }], asking);
    expect(refused.phase).toBe('inprofile');
    expect(refused.error).toContain('not available');
    expect(run([{ type: 'undo-go' }, { type: 'undo-ok' }], asking).phase).toBe('pending');
  });

  it('busy phases ignore further events', () => {
    const planning = run([{ type: 'confirm' }]);
    expect(reduce(planning, { type: 'dismiss' }, limits)).toBe(planning);
    expect(keyEvent('planning', 'd')).toBeNull();
  });
});

describe('keys, focus, progress and announcements', () => {
  it('maps A/E/D/U and Esc only where they apply', () => {
    expect(keyEvent('pending', 'a')).toEqual({ type: 'confirm' });
    expect(keyEvent('pending', 'E')).toEqual({ type: 'edit' });
    expect(keyEvent('pending', 'd')).toEqual({ type: 'dismiss' });
    expect(keyEvent('dismissed', 'u')).toEqual({ type: 'restore' });
    expect(keyEvent('inprofile', 'u')).toEqual({ type: 'undo' });
    expect(keyEvent('inprofile', 'a')).toBeNull();
    expect(keyEvent('incv', 'u')).toBeNull();
    expect(keyEvent('confirming', 'Escape')).toEqual({ type: 'cancel' });
    expect(keyEvent('pending', 'Escape')).toBeNull();
  });

  it('focuses the confirm group, not its button, and returns focus to the trigger', () => {
    expect(focusAfter('planning', 'confirming')).toEqual({ kind: 'group' });
    expect(focusAfter('pending', 'editing')).toEqual({ kind: 'field' });
    expect(focusAfter('confirming', 'pending')).toEqual({ kind: 'action', act: 'confirm' });
    expect(focusAfter('editing', 'pending')).toEqual({ kind: 'action', act: 'edit' });
    expect(focusAfter('cvedit', 'inprofile')).toEqual({ kind: 'action', act: 'use' });
    expect(focusAfter('pending', 'dismissed')).toEqual({ kind: 'card' });
    expect(focusAfter('confirming', 'accepting')).toBeNull();
  });

  it('counts saved and dismissed separately', () => {
    const cards = [run(toProfile), run([{ type: 'dismiss' }]), initialCard(claim), initialCard(claim)];
    expect(progress(cards).text).toBe('1 saved, 1 dismissed, 2 to review');
  });

  it('announces what appeared and how to reach the next action', () => {
    expect(announcement(initialCard(claim), run([{ type: 'confirm' }, { type: 'plan-ok', plan }]))).toMatch(/Tab to "Yes, this is true: add to profile"/);
    expect(announcement(run([{ type: 'dismiss' }]), initialCard(claim))).toBe('S1 restored to not reviewed.');
    expect(announcement(initialCard(claim), run([{ type: 'dismiss' }]))).toMatch(/Press U or choose Restore/);
    const accepted = run(toProfile);
    expect(announcement(run(toProfile.slice(0, 3)), accepted)).toBe('S1 added to your profile. A backup was written first: profile.backup-1.yaml.');
  });

  it('starts from the server status, including a saved CV revision', () => {
    expect(initialCard({ ...claim, status: 'rejected' }).phase).toBe('dismissed');
    const accepted = initialCard({ ...claim, status: 'accepted', accepted_text: 'Edited.', write: { backup: 'b.yaml' } });
    expect(accepted).toMatchObject({ phase: 'inprofile', wording: 'Edited.', backup: 'b.yaml' });
    expect(initialCard({ ...claim, status: 'accepted' }, 'rev-9')).toMatchObject({ phase: 'incv', revision: 'rev-9' });
  });
});
