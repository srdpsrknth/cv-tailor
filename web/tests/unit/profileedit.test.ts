import { describe, expect, it } from 'vitest';
import profile from '../../src/api/fixtures/profile.json';
import {
  applyOperations, blankLike, buildOperations, clone, countryRuleLines, type Doc, entryTitle, fieldId, findSample, type Json, pathLabel,
} from '../../src/lib/profileedit';

const original = () => clone(profile.document) as Doc;

describe('buildOperations', () => {
  it('is empty when nothing changed', () => {
    expect(buildOperations(original(), original())).toEqual([]);
  });

  it('writes only the field that changed', () => {
    const draft = original();
    (draft.identity as Record<string, unknown>).location = 'Hamburg, Germany';
    expect(buildOperations(original(), draft)).toEqual([{ op: 'set', path: ['identity', 'location'], value: 'Hamburg, Germany' }]);
  });

  it('turns a removed bullet and an added one into remove and insert, and replays to the draft', () => {
    const draft = original();
    const bullets = (draft.experience as { bullets: string[] }[])[0].bullets;
    bullets.splice(1, 1);
    bullets.push('A new, synthetic bullet.');
    bullets.push('Another new, synthetic bullet.');
    const ops = buildOperations(original(), draft);
    expect(ops.map((o) => o.op)).toEqual(['remove', 'insert', 'insert']);
    expect(ops[0].path).toEqual(['experience', 0, 'bullets', 1]);
    expect(applyOperations(original(), ops)).toEqual(draft);
  });

  it('turns a reorder into move operations, not a rewrite', () => {
    const draft = original();
    (draft.experience as unknown[]).reverse();
    const ops = buildOperations(original(), draft);
    expect(ops.every((o) => o.op === 'move')).toBe(true);
    expect(applyOperations(original(), ops)).toEqual(draft);
  });

  it('edits in place when the list keeps its length', () => {
    const draft = original();
    (draft.experience as { role: string }[])[1].role = 'Senior Analyst';
    expect(buildOperations(original(), draft)).toEqual([{ op: 'set', path: ['experience', 1, 'role'], value: 'Senior Analyst' }]);
  });

  it('sets a new country override as one set with the empty keys left out', () => {
    const draft = original();
    draft.rules = { country_overrides: { DE: { work_authorization: '', requires_employer_support: false, authorization_basis: null, tailoring_guidance: null } } };
    expect(buildOperations(original(), draft)).toEqual([
      { op: 'set', path: ['rules'], value: { country_overrides: { DE: { requires_employer_support: false } } } },
    ]);
  });

  it('removes a dropped mapping key', () => {
    const before = original();
    before.rules = { country_overrides: { DE: { work_authorization: 'X', requires_employer_support: true } } };
    const draft = clone(before);
    delete (draft.rules as { country_overrides: Record<string, unknown> }).country_overrides.DE;
    expect(buildOperations(before, draft)).toEqual([{ op: 'remove', path: ['rules', 'country_overrides', 'DE'] }]);
  });

  it('writes the section order whole, like WP2 does', () => {
    const draft = original();
    draft.cv_section_order = ['skills', 'experience'];
    draft.cv_hidden_sections = ['languages'];
    expect(buildOperations(original(), draft)).toEqual([
      { op: 'set', path: ['cv_section_order'], value: ['skills', 'experience'] },
      { op: 'set', path: ['cv_hidden_sections'], value: ['languages'] },
    ]);
  });

  it('never writes the schema version', () => {
    const draft = original();
    draft.version = '9.9';
    expect(buildOperations(original(), draft)).toEqual([]);
  });

  it('leaves keys it was not given untouched (unknown fields survive)', () => {
    const before = original();
    before.future_field = { keep: 'me' };
    const draft = clone(before);
    (draft.identity as Record<string, unknown>).tagline = 'New tagline';
    const ops = buildOperations(before, draft);
    expect(ops).toHaveLength(1);
    expect(applyOperations(before, ops).future_field).toEqual({ keep: 'me' });
  });
});

describe('labels and samples', () => {
  it('matches the server path text', () => {
    expect(pathLabel(['experience', 0, 'role'])).toBe('experience[0].role');
    expect(pathLabel(['rules', 'country_overrides', 'DE'])).toBe('rules.country_overrides.DE');
    expect(fieldId(['experience', 0, 'role'])).toBe('pf-experience-0-role');
  });
  it('titles an entry by what identifies it', () => {
    expect(entryTitle({ company: 'Northwind', role: 'Analyst' }, 0)).toBe('Analyst, Northwind');
    expect(entryTitle({ x: 1 }, 2)).toBe('Entry 3');
  });
  it('copies the shape of a sibling for a new entry and refuses to guess without one', () => {
    const doc = original();
    const sample = findSample(doc, ['experience', 1, 'selected_projects']);
    expect(sample).toMatchObject({ name: 'Attribution Rebuild' }); // an empty list borrows the shape of another role's
    expect(findSample(doc, ['experience'])).toBeTruthy();
    expect(blankLike(undefined)).toBeNull();
    const blank = blankLike((doc.experience as Json[])[0]) as Record<string, unknown>;
    expect(Object.keys(blank)).toEqual(Object.keys((doc.experience as Record<string, unknown>[])[0]));
    expect(blank.role).toBe('');
    expect(blank.bullets).toEqual([]);
  });
});

describe('countryRuleLines', () => {
  it('says which rule applies to which country, in the profile\'s own words', () => {
    const lines = countryRuleLines({
      visa_label: 'Visa-X',
      home_countries: ['Germany', 'DE'],
      country_overrides: {
        DE: { work_authorization: 'EU Blue Card', requires_employer_support: false },
        UK: { work_authorization: '', requires_employer_support: true },
      },
    });
    const by = Object.fromEntries(lines.map((l) => [l.where, l.text]));
    expect(by.DE).toContain('The CV shows "EU Blue Card"');
    expect(by.DE).toContain('does not mention sponsorship');
    expect(by.UK).toContain('no work-authorization label');
    expect(by.UK).toContain('addresses employer sponsorship');
    expect(by.Germany).toContain('Home country');
    expect(by['Any other country']).toContain('"Visa-X"');
  });
  it('still answers for a profile with no rules', () => {
    expect(countryRuleLines(null).map((l) => l.where)).toEqual(['Any other country']);
  });
});
