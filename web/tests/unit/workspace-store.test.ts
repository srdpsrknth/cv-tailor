import { describe, expect, it, vi } from 'vitest';
import { createHttpApi } from '../../src/api/http';
import { createMockApi } from '../../src/api/mock';
import { WorkspaceStore } from '../../src/lib/workspace.svelte';

const JOB = '20261127_nordwind_analytics';

async function settle(store: WorkspaceStore, until: () => boolean): Promise<void> {
  for (let i = 0; i < 50 && !until(); i += 1) await new Promise((r) => setTimeout(r, 0));
  expect(until()).toBe(true);
  void store;
}

async function loaded(options = {}) {
  const store = new WorkspaceStore(createMockApi(options), 'analyst_a', JOB);
  await store.load();
  return store;
}

describe('workspace store against the mock API', () => {
  it('asks for no re-render data for an answers-only application, which has nothing to re-render', async () => {
    const api = createMockApi();
    const real = api.getApplication.bind(api);
    api.getApplication = async (p, j) => ({ ...(await real(p, j)), status: 'Answers only' });
    const sourceId = vi.spyOn(api, 'renderSourceId');
    const limits = vi.spyOn(api, 'renderLimits');
    const store = new WorkspaceStore(api, 'analyst_a', JOB);
    await store.load();
    await new Promise((r) => setTimeout(r, 0));
    expect(store.detail?.status).toBe('Answers only');
    expect(store.canRerender).toBe(false);
    expect(sourceId).not.toHaveBeenCalled();
    expect(limits).not.toHaveBeenCalled();
  });


  it('loads the application, the claims and the API fit figures', async () => {
    const store = await loaded();
    expect(store.cards.map((c) => c.phase)).toEqual(['pending', 'pending', 'pending', 'pending']);
    expect(store.fit?.limit).toBe(2);
    expect(store.canRerender).toBe(true);
    expect(store.blocks.length).toBeGreaterThan(20);
  });

  it('keeps the two approvals separate: the profile write never saves a revision', async () => {
    const store = await loaded();
    store.dispatch(1, { type: 'confirm' });
    await settle(store, () => store.card(1).phase === 'confirming');
    expect(store.card(1).plan?.changes).toHaveLength(1);
    expect(store.focus).toMatchObject({ number: 1, target: { kind: 'group' } });
    store.dispatch(1, { type: 'accept' });
    await settle(store, () => store.card(1).phase === 'inprofile');
    expect(store.live).toMatch(/added to your profile\. A backup was written first: profile\.backup-/);
    expect(store.revisions).toHaveLength(0);

    store.dispatch(1, { type: 'use' });
    await settle(store, () => store.card(1).phase === 'cvedit');
    store.dispatch(1, { type: 'placement', value: 'add' });
    store.dispatch(1, { type: 'approve' });
    await settle(store, () => store.card(1).phase === 'incv');
    expect(store.revisions[0].claim).toBe(1);
    expect(store.inserts).toHaveLength(1);
    expect(store.live).toBe('CV revision saved with S1. The original draft is kept.');
  });

  it('records a dismissal and restores it', async () => {
    const api = createMockApi();
    const reject = vi.spyOn(api, 'rejectClaim');
    const store = new WorkspaceStore(api, 'analyst_a', JOB);
    await store.load();
    store.dispatch(3, { type: 'dismiss' });
    expect(store.card(3).phase).toBe('dismissed');
    expect(reject).toHaveBeenCalledWith('analyst_a', JOB, 3);
    store.dispatch(3, { type: 'restore' });
    expect(store.card(3).phase).toBe('pending');
    expect(store.live).toBe('S3 restored to not reviewed.');
  });

  it('shows a failed accept on the card and leaves the confirm open', async () => {
    const store = await loaded({ failAccept: [2] });
    store.dispatch(2, { type: 'confirm' });
    await settle(store, () => store.card(2).phase === 'confirming');
    store.dispatch(2, { type: 'accept' });
    await settle(store, () => store.card(2).error !== null);
    expect(store.card(2).phase).toBe('confirming');
    expect(store.live).toMatch(/^S2: Writing the profile failed/);
  });

  it('with the real client, undo posts the backup name and only forces when told to', async () => {
    const calls: unknown[] = [];
    const fetch = vi.fn(async (url: string, init: RequestInit) => {
      calls.push([url, JSON.parse(String(init.body)), (init.headers as Record<string, string>)['X-CV-Tailor']]);
      return new Response(JSON.stringify({ reverted: [1], restored_backup: 'b', safety_backup: 's', forced: false }), { status: 200 });
    });
    const api = createHttpApi({ fetch: fetch as unknown as typeof globalThis.fetch });
    await api.undoClaim('analyst_a', JOB, 1, 'profile.backup-1.yaml');
    await api.undoClaim('analyst_a', JOB, 1, 'profile.backup-1.yaml', true);
    const url = `/api/v2/profiles/analyst_a/applications/${JOB}/claims/1/undo`;
    expect(calls).toEqual([
      [url, { backup: 'profile.backup-1.yaml', force: false }, '1'],
      [url, { backup: 'profile.backup-1.yaml', force: true }, '1'],
    ]);
  });

  it('a profile that changed since is asked about, and restored only after the user confirms', async () => {
    const store = await loaded({ undoNeedsForce: true });
    store.dispatch(1, { type: 'confirm' });
    await settle(store, () => store.card(1).phase === 'confirming');
    store.dispatch(1, { type: 'accept' });
    await settle(store, () => store.card(1).phase === 'inprofile');
    store.dispatch(1, { type: 'undo' });
    store.dispatch(1, { type: 'undo-go' });
    await settle(store, () => store.card(1).forceUndo);
    // Back at the confirm step, with the server's reason, and the profile still holding the entry.
    expect(store.card(1).phase).toBe('undo-confirm');
    expect(store.card(1).error).toMatch(/profile has changed/);
    expect(store.claim(1).status).toBe('accepted');
    store.dispatch(1, { type: 'undo-go' });
    await settle(store, () => store.card(1).phase === 'pending');
    expect(store.claim(1).status).toBe('pending');
  });

  it('sends edited wording, and only edited wording, to plan and accept', async () => {
    const calls: unknown[] = [];
    const fetch = vi.fn(async (url: string, init: RequestInit) => {
      calls.push([url, init.body ? JSON.parse(String(init.body)) : null, (init.headers as Record<string, string>)['X-CV-Tailor']]);
      return new Response(JSON.stringify({ accepted: [1], skipped: [], changes: [], approach: 'x', warnings: [], dry_run: true }), { status: 200 });
    });
    const api = createHttpApi({ fetch: fetch as unknown as typeof globalThis.fetch });
    await api.planClaim('analyst_a', JOB, 1, null);
    await api.acceptClaim('analyst_a', JOB, 1, 'Edited.');
    expect(calls).toEqual([
      [`/api/v2/profiles/analyst_a/applications/${JOB}/claims/plan`, { numbers: [1], edits: null }, '1'],
      [`/api/v2/profiles/analyst_a/applications/${JOB}/claims/accept`, { numbers: [1], edits: { '1': 'Edited.' }, expected_version: null, expected_profile_version: null }, '1'],
    ]);
  });
});
