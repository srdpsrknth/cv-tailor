import { describe, expect, it, vi } from 'vitest';
import { createMockApi } from '../../src/api/mock';
import { MOCK_GAP_PHRASE } from '../../src/api/edit-mock';
import { bulletKey, letterKey } from '../../src/lib/edits';
import { WorkspaceStore } from '../../src/lib/workspace.svelte';

const JOB = '20261127_nordwind_analytics';

async function loaded(options = {}) {
  const api = createMockApi(options);
  const store = new WorkspaceStore(api, 'analyst_a', JOB);
  await store.load();
  await new Promise((r) => setTimeout(r, 0));
  return { store, api };
}

const typeAndKeep = (store: WorkspaceStore, key: string, saved: string, text: string) => {
  store.edit.begin(key, saved);
  store.edit.type(text);
  store.edit.commit(saved);
};

describe('the edit session', () => {
  it('loads the server limits and presets and lists no versions yet', async () => {
    const { store } = await loaded();
    expect(store.edit.limits?.bullet_chars).toBe(320);
    expect(store.edit.limits?.layout_presets.map((p) => p.label)).toEqual(['Automatic', 'Comfortable', 'Standard', 'Compact']);
    expect(store.edit.revisions).toEqual([]);
    expect(store.edit.canRender).toBe(false);
    expect(store.edit.note).toMatch(/No manual edits/);
  });

  it('shows an edit on the sheet, marks it, and counts it as not yet rendered', async () => {
    const { store } = await loaded();
    const saved = store.detail!.content as { cv: { experience: { bullets: string[] }[] } };
    typeAndKeep(store, bulletKey(0, 0), saved.cv.experience[0].bullets[0], 'A shorter bullet.');
    const block = store.blocks.find((b) => b.kind === 'bullet' && b.edit?.key === bulletKey(0, 0));
    expect(block).toMatchObject({ text: 'A shorter bullet.', edit: { edited: true } });
    expect(store.edit.count).toBe(1);
    expect(store.edit.note).toBe('1 manual edit not yet rendered.');
    expect(store.edit.canRender).toBe(true);
    expect(store.live).toMatch(/Edit kept/);
  });

  it('re-render sends the edits and the preset, saves a new version and leaves the originals alone', async () => {
    const { store, api } = await loaded();
    const render = vi.spyOn(api, 'renderRevision');
    const saved = store.detail!.content as { cv: { experience: { bullets: string[] }[] }; cover_letter: { paragraphs: string[] } };
    typeAndKeep(store, bulletKey(0, 0), saved.cv.experience[0].bullets[0], 'A shorter bullet.');
    typeAndKeep(store, letterKey(1), saved.cover_letter.paragraphs[1], 'A new second paragraph.');
    store.edit.preset = 'compact';
    await store.edit.render();

    const body = render.mock.calls[0][2];
    expect(body.layout_preset).toBe('compact');
    expect(body.expected_source_id).toBe('mock-source-id');
    expect((body.edits as { cv: { experience: { bullets: string[] }[] } }).cv.experience[0].bullets[0]).toBe('A shorter bullet.');
    expect((body.edits as { cover_letter: { paragraphs: string[] } }).cover_letter.paragraphs[1]).toBe('A new second paragraph.');
    expect(store.edit.outcome).toMatchObject({ kind: 'saved' });
    expect(store.edit.revisions).toHaveLength(1);
    expect(store.edit.versionLabel(store.edit.revisions[0])).toMatch(/^Version 1/);
    expect(store.edit.dirty).toBe(false);
    expect(store.edit.note).toBe('2 manual edits, all in the newest version.');
    expect(store.live).toMatch(/^Saved as Version 1, .+\. Earlier versions and the original draft are unchanged\./);
    // The saved content the sheet started from is exactly what it was.
    expect((store.detail!.content as typeof saved).cv.experience[0].bullets[0]).toBe(saved.cv.experience[0].bullets[0]);

    // A second render adds a second version, newest first.
    typeAndKeep(store, bulletKey(0, 1), saved.cv.experience[0].bullets[1], 'Another change.');
    await store.edit.render();
    expect(store.edit.revisions).toHaveLength(2);
    expect(store.edit.versionNumber(store.edit.revisions[0].id)).toBe(2);
  });

  it('a density change alone can be rendered', async () => {
    const { store, api } = await loaded();
    const render = vi.spyOn(api, 'renderRevision');
    store.edit.preset = 'comfortable';
    expect(store.edit.canRender).toBe(true);
    await store.edit.render();
    expect(render.mock.calls[0][2].edits).toBeNull();
    expect(store.edit.revisions).toHaveLength(1);
  });

  it('shows a refused re-render as a problem list, saves nothing and keeps the edits', async () => {
    const { store } = await loaded();
    const saved = store.detail!.content as { cv: { experience: { bullets: string[] }[] } };
    typeAndKeep(store, bulletKey(0, 0), saved.cv.experience[0].bullets[0], `${MOCK_GAP_PHRASE} with dbt.`);
    await store.edit.render();
    expect(store.edit.outcome).toMatchObject({ kind: 'invalid' });
    expect(store.edit.outcome && 'problems' in store.edit.outcome ? store.edit.outcome.problems[0] : '').toMatch(/gap or missing experience/);
    expect(store.edit.revisions).toHaveLength(0);
    expect(store.edit.count).toBe(1);
    expect(store.edit.dirty).toBe(true);
    expect(store.live).toMatch(/^Not saved: 1 problem with the edits\. Nothing was changed\./);
  });

  it('tells the user when the saved content changed underneath their edit', async () => {
    const { store, api } = await loaded();
    vi.spyOn(api, 'renderSourceId').mockResolvedValue('older-id');
    await store.edit.load();
    store.edit.preset = 'standard';
    await store.edit.render();
    expect(store.edit.outcome).toMatchObject({ kind: 'stale' });
    expect(store.edit.revisions).toHaveLength(0);
  });

  it('Esc and Revert put the wording back, and a committed edit is not lost by opening another item', async () => {
    const { store } = await loaded();
    const saved = store.detail!.content as { cv: { experience: { bullets: string[] }[] } };
    store.edit.begin(bulletKey(0, 0), saved.cv.experience[0].bullets[0]);
    store.edit.type('Never kept.');
    store.edit.cancel();
    expect(store.edit.count).toBe(0);
    expect(store.edit.state.returnFocus).toBe(bulletKey(0, 0));

    typeAndKeep(store, bulletKey(0, 0), saved.cv.experience[0].bullets[0], 'Kept.');
    store.edit.begin(bulletKey(0, 1), saved.cv.experience[0].bullets[1]);
    expect(store.edit.edits[bulletKey(0, 0)]).toBe('Kept.');
    store.edit.cancel();
    store.edit.revert(bulletKey(0, 0));
    expect(store.edit.count).toBe(0);
  });

  it('keeps an over-long bullet open, using the server limit', async () => {
    const { store } = await loaded();
    const saved = store.detail!.content as { cv: { experience: { bullets: string[] }[] } };
    store.edit.begin(bulletKey(0, 0), saved.cv.experience[0].bullets[0]);
    store.edit.type('y'.repeat(335));
    store.edit.commit(saved.cv.experience[0].bullets[0]);
    expect(store.edit.active).not.toBeNull();
    expect(store.edit.state.problem).toBe('Over by 15 characters. Shorten to 320.');
    expect(store.live).toBe('Over by 15 characters. Shorten to 320.');
  });

  it('asks the candidate switch to confirm while edits are unrendered', async () => {
    const { store } = await loaded();
    expect(store.edit.dirty).toBe(false);
    store.edit.preset = 'compact';
    expect(store.edit.dirty).toBe(true);
  });
});

describe('Restore survives a reload', () => {
  it('records the restore on the server and shows the card dismissed again if that fails', async () => {
    const api = createMockApi();
    const restore = vi.spyOn(api, 'restoreClaim');
    const store = new WorkspaceStore(api, 'analyst_a', JOB);
    await store.load();
    store.dispatch(3, { type: 'dismiss' });
    await new Promise((r) => setTimeout(r, 0));
    store.dispatch(3, { type: 'restore' });
    await new Promise((r) => setTimeout(r, 0));
    expect(restore).toHaveBeenCalledWith('analyst_a', JOB, 3);
    expect((await api.getClaims('analyst_a', JOB)).find((c) => c.number === 3)?.status).toBe('pending');

    restore.mockRejectedValueOnce(new Error('The application record could not be saved.'));
    store.dispatch(3, { type: 'dismiss' });
    await new Promise((r) => setTimeout(r, 0));
    store.dispatch(3, { type: 'restore' });
    await new Promise((r) => setTimeout(r, 5));
    expect(store.card(3).phase).toBe('dismissed');
    expect(store.card(3).error).toMatch(/^Not restored/);
    expect(store.live).toMatch(/not restored/);
  });
});
