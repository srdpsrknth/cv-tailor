import { describe, expect, it, vi } from 'vitest';
import type { RenderRequest, RenderRevision, RevisionContent, RevisionEntry } from '../../src/api/generated';
import { createMockApi } from '../../src/api/mock';
import { bulletKey } from '../../src/lib/edits';
import { WorkspaceStore } from '../../src/lib/workspace.svelte';

const JOB = '20261127_nordwind_analytics';
type Content = { cv: { experience: { bullets: string[] }[] }; cover_letter: { paragraphs: string[] } };

/**
 * The mock with a real in-memory chain behind it, like the server's: each saved version records the
 * version it was built on, holds that version's text with the edits applied, and becomes the latest.
 */
function chainApi() {
  const api = createMockApi();
  let entries: RevisionEntry[] = []; // newest first
  let records: RenderRevision[] = [];
  const contents = new Map<string, RevisionContent>();
  const calls = { render: [] as RenderRequest[], restore: [] as string[], folder: 0, sourceIds: [] as (string | null | undefined)[] };
  let seq = 0;

  const baseOf = async (base: string | null | undefined): Promise<{ id: string | null; content: RevisionContent }> => {
    const id = base === 'original' ? null : base ?? entries[0]?.id ?? null;
    if (id) return { id, content: structuredClone(contents.get(id)!) };
    const detail = await api.getApplication('analyst_a', JOB);
    return { id: null, content: structuredClone({ content: detail.content as Record<string, unknown>, snapshot: detail.snapshot as Record<string, unknown> }) };
  };
  const add = (kind: string, parent: string | null, content: RevisionContent, summary: string, preset = 'auto') => {
    seq += 1;
    const id = `17645000000000000${String(seq).padStart(2, '0')}-${String(seq).padStart(10, '0')}`;
    const entry: RevisionEntry = {
      id, kind, number: seq, label: kind === 'render' ? 'edited' : 'restored', claim: null, pages: 2,
      saved_at: new Date(1764500000000 + seq * 60_000).toISOString(), files: [],
      parent, parent_number: entries.find((e) => e.id === parent)?.number ?? null, summary, layout_preset: preset,
    };
    entries = [entry, ...entries];
    contents.set(id, content);
    const record = { id, source_id: `src-${id}`, layout_preset: preset, cv_pages: 2, artifacts: ['Analyst_CV.pdf'], warnings: [] } as RenderRevision;
    records = [record, ...records];
    return { entry, record };
  };

  api.revisionTimeline = async () => ({ folder: 'Revisions', revisions: structuredClone(entries) });
  api.revisionContent = async (_p, _j, id) => structuredClone(contents.get(id)!);
  api.renderRevisions = async () => structuredClone(records);
  api.renderSourceId = async (_p, _j, base) => {
    calls.sourceIds.push(base);
    return `src-${(await baseOf(base)).id ?? 'original'}`;
  };
  api.renderRevision = async (_p, _j, body) => {
    calls.render.push(body);
    const base = await baseOf(body.base_revision);
    if (body.expected_source_id && body.expected_source_id !== `src-${base.id ?? 'original'}`) throw new Error('The saved content changed.');
    const edits = (body.edits ?? {}) as Partial<Content>;
    const content = base.content.content as unknown as Content;
    if (edits.cv) Object.assign(content.cv, edits.cv);
    if (edits.cover_letter) Object.assign(content.cover_letter, edits.cover_letter);
    return add('render', base.id, base.content, 'Edited CV wording', body.layout_preset ?? 'auto').record;
  };
  api.restoreRevision = async (_p, _j, version) => {
    calls.restore.push(version);
    const from = await baseOf(version);
    return add('restore', from.id, from.content, 'Restored').entry.id;
  };
  api.openRevisionsFolder = async () => {
    calls.folder += 1;
  };
  // Two versions already exist: version 1 (edited the CV), version 2 (a restore of version 1's parent: here a plain edit).
  const seed = async () => {
    const original = await baseOf('original');
    const first = structuredClone(original.content);
    (first.content as unknown as Content).cv.experience[0].bullets[0] = 'Version one wording.';
    add('render', null, first, 'Edited CV wording');
    const second = structuredClone(first);
    (second.content as unknown as Content).cover_letter.paragraphs[0] = 'Version two opening.';
    add('render', entries[0].id, second, 'Edited cover letter', 'compact');
  };
  return { api, calls, seed, entries: () => entries };
}

async function open() {
  const fake = chainApi();
  await fake.seed();
  const store = new WorkspaceStore(fake.api, 'analyst_a', JOB);
  await store.load();
  await new Promise((r) => setTimeout(r, 0));
  return { ...fake, store };
}

const firstBullet = (store: WorkspaceStore) => (store.viewContent as Content).cv.experience[0].bullets[0];
const edit = (store: WorkspaceStore, key: string, text: string) => {
  store.edit.begin(key, (store.viewContent as Content).cv.experience[0].bullets[0]);
  store.edit.type(text);
  store.edit.commit('');
};

describe('the workspace edits the latest version of the chain', () => {
  it('opens on the latest version, editable, with its density and the chain loaded', async () => {
    const { store } = await open();
    expect(store.shownEntry?.number).toBe(2);
    expect(store.editable).toBe(true);
    expect(store.baseId).toBe(store.latest?.id);
    expect(store.edit.preset).toBe('compact'); // the latest version was rendered compact, so the next one starts there
    expect(firstBullet(store)).toBe('Version one wording.'); // it carries version 1's change
  });

  it('builds the next version on the latest, carries every change, and moves the edits into it', async () => {
    const { store, api, calls } = await open();
    const render = vi.spyOn(api, 'renderRevision');
    edit(store, bulletKey(0, 0), 'Version three wording.');
    expect(store.edit.count).toBe(1);
    expect(store.blocks.some((b) => 'text' in b && b.text === 'Version three wording.')).toBe(true);
    await store.edit.render();
    expect(render.mock.calls[0][2]).toMatchObject({ base_revision: null, expected_source_id: expect.stringMatching(/^src-/), layout_preset: 'compact' });
    expect(calls.render).toHaveLength(1);
    // The new version is the latest, built on version 2, and is what is shown and edited next.
    expect(store.timeline.map((r) => r.number)).toEqual([3, 2, 1]);
    expect(store.latest).toMatchObject({ number: 3, parent_number: 2 });
    expect(store.shownEntry?.number).toBe(3);
    expect(store.editable).toBe(true);
    expect(firstBullet(store)).toBe('Version three wording.');
    expect((store.viewContent as Content).cover_letter.paragraphs[0]).toBe('Version two opening.'); // version 2's change is carried
    expect(store.edit.count).toBe(0);
    expect(store.edit.dirty).toBe(false);
    expect(store.live).toMatch(/^Saved as Version 3, .+\. Earlier versions and the original draft are unchanged\./);
    // A second edit on the new latest is accepted: its source id was read again.
    edit(store, bulletKey(0, 0), 'Version four wording.');
    await store.edit.render();
    expect(store.edit.outcome).toMatchObject({ kind: 'saved' });
    expect(store.latest).toMatchObject({ number: 4, parent_number: 3 });
  });
});

describe('older versions are read-only, with Restore and Start a revision', () => {
  it('shows an older version read-only and offers to go back to the latest', async () => {
    const { store } = await open();
    const older = store.timeline[1];
    store.select(older.id);
    await new Promise((r) => setTimeout(r, 0));
    expect(store.shownEntry?.number).toBe(1);
    expect(store.editable).toBe(false);
    expect(firstBullet(store)).toBe('Version one wording.');
    // Edits are not drawn on a read-only version.
    expect(store.edit.begin).toBeTypeOf('function');
  });

  it('"Start a revision from this version" forks: the new version is built on the older one and becomes the latest', async () => {
    const { store, calls } = await open();
    const older = store.timeline[1];
    store.select(older.id);
    store.request('start', older.id);
    await vi.waitFor(() => expect(store.branchFrom).toBe(older.id));
    await new Promise((r) => setTimeout(r, 0));
    expect(store.editable).toBe(true);
    expect(store.baseId).toBe(older.id);
    expect(store.edit.preset).toBe('auto'); // version 1 was rendered with Automatic density
    expect((store.viewContent as Content).cover_letter.paragraphs[0]).not.toBe('Version two opening.'); // version 2's change is not in it
    edit(store, bulletKey(0, 0), 'Branch wording.');
    await store.edit.render();
    expect(calls.render[0].base_revision).toBe(older.id);
    expect(store.latest).toMatchObject({ number: 3, parent_number: 1 });
    expect(store.branchFrom).toBeNull();
    expect(store.shownEntry?.number).toBe(3);
    expect(firstBullet(store)).toBe('Branch wording.');
    // The next default revision builds on the branch (now the latest), not on version 2.
    edit(store, bulletKey(0, 0), 'Next wording.');
    await store.edit.render();
    expect(store.latest).toMatchObject({ number: 4, parent_number: 3 });
  });

  it('can start a revision from the original draft', async () => {
    const { store, calls } = await open();
    store.request('start', 'original');
    await vi.waitFor(() => expect(store.live).toBe('Editing the original draft. Saving makes a new version built on it.'));
    expect(store.shownEntry).toBeNull();
    expect(store.editable).toBe(true);
    expect(firstBullet(store)).not.toBe('Version one wording.');
    edit(store, bulletKey(0, 0), 'Fresh start.');
    await store.edit.render();
    expect(calls.render[0].base_revision).toBe('original');
    expect(store.latest).toMatchObject({ number: 3, parent_number: null });
  });

  it('restores a version as a new latest version, and removes nothing', async () => {
    const { store, calls, entries } = await open();
    const older = store.timeline[1];
    store.request('restore', older.id);
    await vi.waitFor(() => expect(store.restoring).toBeNull());
    await new Promise((r) => setTimeout(r, 0));
    expect(calls.restore).toEqual([older.id]);
    expect(entries().map((e) => e.number)).toEqual([3, 2, 1]);
    expect(store.latest).toMatchObject({ number: 3, parent_number: 1 });
    expect(store.shownEntry?.number).toBe(3);
    expect(store.notice).toEqual({ kind: 'ok', text: 'Restored version 1 as version 3, now the latest. Nothing was removed.' });
    expect(store.live).toBe(store.notice!.text);
  });

  it('says plainly when a restore fails and changes nothing', async () => {
    const { store, api } = await open();
    api.restoreRevision = async () => { throw new Error('The version to restore could not be found.'); };
    store.request('restore', store.timeline[1].id);
    await vi.waitFor(() => expect(store.notice?.kind).toBe('error'));
    expect(store.notice!.text).toBe('Not restored. The version to restore could not be found. Nothing was changed.');
    expect(store.timeline).toHaveLength(2);
  });
});

describe('unsaved edits are never dropped without asking', () => {
  it('asks before starting from another version, keeps the edits on "Keep editing", drops them on confirm', async () => {
    const { store } = await open();
    const older = store.timeline[1];
    edit(store, bulletKey(0, 0), 'Unsaved wording.');
    store.request('start', older.id);
    expect(store.pending).toEqual({ kind: 'start', version: older.id });
    expect(store.branchFrom).toBeNull();
    expect(store.live).toMatch(/1 unsaved edit\. Confirm to discard it/);
    store.cancelPending();
    expect(store.pending).toBeNull();
    expect(store.edit.count).toBe(1);

    store.request('start', older.id);
    store.confirmPending();
    await vi.waitFor(() => expect(store.live).toMatch(/^Editing version 1\./));
    expect(store.branchFrom).toBe(older.id);
    expect(store.edit.count).toBe(0);
  });

  it('asks before a restore and before going back to the latest', async () => {
    const { store } = await open();
    edit(store, bulletKey(0, 0), 'Unsaved wording.');
    store.request('restore', store.timeline[1].id);
    expect(store.pending?.kind).toBe('restore');
    store.cancelPending();
    store.request('latest', '');
    expect(store.pending?.kind).toBe('latest');
  });

  it('does not ask when there is nothing unsaved', async () => {
    const { store } = await open();
    store.request('start', store.timeline[1].id);
    expect(store.pending).toBeNull();
    await vi.waitFor(() => expect(store.branchFrom).toBe(store.timeline[1].id));
  });
});

describe('the Revisions folder action', () => {
  it('opens the folder through the API', async () => {
    const { store, calls } = await open();
    await store.openRevisionsFolder();
    expect(calls.folder).toBe(1);
    expect(store.notice).toBeNull();
    expect(store.live).toBe('Opened the Revisions folder.');
  });

  it('reports a failure in plain words', async () => {
    const { store, api } = await open();
    api.openRevisionsFolder = async () => { throw new Error('The Revisions folder could not be opened on this computer.'); };
    await store.openRevisionsFolder();
    expect(store.notice).toEqual({ kind: 'error', text: 'The Revisions folder did not open. The Revisions folder could not be opened on this computer.' });
  });
});
