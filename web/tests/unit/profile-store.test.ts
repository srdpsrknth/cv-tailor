import { describe, expect, it } from 'vitest';
import { createMockApi } from '../../src/api/mock';
import { ProfileEditor, parsePath } from '../../src/lib/profile.svelte';

async function loaded(options = {}) {
  const editor = new ProfileEditor(createMockApi(options), 'analyst_a');
  await editor.load();
  return editor;
}

describe('profile edit plan state', () => {
  it('starts clean, and an edit makes it dirty', async () => {
    const e = await loaded();
    expect(e.phase).toBe('editing');
    expect(e.dirty).toBe(false);
    e.set(['identity', 'location'], 'Hamburg, Germany');
    expect(e.dirty).toBe(true);
    expect(e.operations).toEqual([{ op: 'set', path: ['identity', 'location'], value: 'Hamburg, Germany' }]);
  });

  it('goes edit -> plan -> save, and names the backup only after saving', async () => {
    const e = await loaded();
    e.set(['identity', 'location'], 'Hamburg, Germany');
    await e.review();
    expect(e.phase).toBe('reviewing');
    expect(e.plan?.changed).toBe(true);
    expect(e.backup).toBeNull();
    await e.save();
    expect(e.phase).toBe('saved');
    expect(e.backup).toMatch(/^profile\.backup-/);
    expect(e.dirty).toBe(false);
    expect((e.original.identity as Record<string, unknown>).location).toBe('Hamburg, Germany');
  });

  it('does not save without a reviewed plan', async () => {
    const e = await loaded();
    e.set(['identity', 'location'], 'Hamburg, Germany');
    await e.save();
    expect(e.phase).toBe('editing');
    expect(e.backup).toBeNull();
  });

  it('throws a plan away when you edit again, so what is saved is what was shown', async () => {
    const e = await loaded();
    e.set(['identity', 'location'], 'Hamburg, Germany');
    await e.review();
    e.set(['identity', 'location'], 'Munich, Germany');
    expect(e.phase).toBe('editing');
    expect(e.plan).toBeNull();
  });

  it('keeps edits when a problem comes back, and attaches it to its field', async () => {
    const e = await loaded();
    e.set(['identity', 'email'], 'not-an-address');
    await e.review();
    expect(e.phase).toBe('editing');
    expect(e.dirty).toBe(true);
    expect(e.problemsAt(['identity', 'email'])[0].message).toMatch(/email address/);
    expect(e.focusPath).toEqual(['identity', 'email']);
    expect(e.live).toMatch(/1 problem/);
  });

  it('reports a profile that changed on disk and keeps the draft until you reload', async () => {
    const e = await loaded({ profile: { stale: true } });
    e.set(['identity', 'location'], 'Hamburg, Germany');
    await e.review();
    await e.save();
    expect(e.error?.code).toBe('stale_profile');
    expect(e.dirty).toBe(true);
    await e.reload();
    expect(e.dirty).toBe(false);
  });

  it('discard returns to the saved profile', async () => {
    const e = await loaded();
    e.set(['identity', 'location'], 'Elsewhere');
    e.discard();
    expect(e.dirty).toBe(false);
  });

  it('has nothing to review when nothing changed', async () => {
    const e = await loaded();
    await e.review();
    expect(e.phase).toBe('editing');
    expect(e.live).toMatch(/no changes/i);
  });

  it('parses a server problem path back into a field path', () => {
    expect(parsePath('experience[0].bullets[2]')).toEqual(['experience', 0, 'bullets', 2]);
  });
});
