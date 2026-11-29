import { flushSync } from 'svelte';
import { describe, expect, it, vi } from 'vitest';
import type { ApiClient, ProfileSummary } from '../../src/api/types';
import { resolveInitialSelection } from '../../src/lib/candidate';
import { CandidateStore } from '../../src/lib/candidate.svelte';

const mira: ProfileSummary = { id: 'mira-okafor', name: 'Mira Okafor', usable: true };
const test: ProfileSummary = { id: 'test-candidate', name: 'Test Candidate', usable: true };
const broken: ProfileSummary = { id: 'old-draft', name: 'Old Draft', usable: false, unusable_reason: 'invalid' };

describe('resolveInitialSelection (ADR 0022)', () => {
  it('restores the remembered profile when it is usable', () => {
    expect(resolveInitialSelection([mira, test], 'test-candidate')).toEqual({ id: 'test-candidate', reason: 'remembered' });
  });

  it('ignores a remembered id that is unknown', () => {
    expect(resolveInitialSelection([mira, test], 'gone')).toEqual({ id: null, reason: 'choose' });
  });

  it('ignores a remembered id that is no longer usable, and falls back to the sole usable profile', () => {
    expect(resolveInitialSelection([mira, broken], 'old-draft')).toEqual({ id: 'mira-okafor', reason: 'sole' });
  });

  it('auto-selects only when exactly one usable profile exists', () => {
    expect(resolveInitialSelection([mira], null)).toEqual({ id: 'mira-okafor', reason: 'sole' });
    expect(resolveInitialSelection([mira, broken], null)).toEqual({ id: 'mira-okafor', reason: 'sole' });
  });

  it('requires a choice with several usable profiles and no valid memory, never picking the first', () => {
    expect(resolveInitialSelection([mira, test], null)).toEqual({ id: null, reason: 'choose' });
  });

  it('selects nothing when no profile is usable', () => {
    expect(resolveInitialSelection([broken], null)).toEqual({ id: null, reason: 'none' });
    expect(resolveInitialSelection([], 'mira-okafor')).toEqual({ id: null, reason: 'none' });
  });
});

function fakeApi(overrides: Partial<ApiClient> = {}): ApiClient {
  return {
    listProfiles: async () => [mira, test, broken],
    getRememberedProfile: async () => null,
    rememberProfile: vi.fn(async () => {}),
    getStatus: async () => ({ cv_pages: null, lines_spare: null, letter_words: null, run_cost_usd: null, month_label: 'November', month_spend_usd: 0 }),
    ...overrides,
  };
}

describe('CandidateStore', () => {
  it('starts with no selection when a choice is required', async () => {
    const store = new CandidateStore(fakeApi());
    await store.init();
    expect(store.selectedId).toBeNull();
    expect(store.loading).toBe(false);
  });

  it('restores the remembered profile at startup', async () => {
    const store = new CandidateStore(fakeApi({ getRememberedProfile: async () => 'test-candidate' }));
    await store.init();
    expect(store.selected?.name).toBe('Test Candidate');
  });

  it('clears screen state on a switch: epoch advances, the banner names both candidates, the id is remembered', async () => {
    const api = fakeApi({ getRememberedProfile: async () => 'mira-okafor' });
    const store = new CandidateStore(api);
    await store.init();
    const before = store.epoch;
    store.requestSwitch('test-candidate');
    await vi.waitFor(() => expect(store.selectedId).toBe('test-candidate'));
    expect(store.epoch).toBe(before + 1);
    expect(store.banner?.text).toContain('Test Candidate');
    expect(store.banner?.text).toContain('Mira Okafor');
    expect(store.banner?.switchBackTo).toBe('mira-okafor');
    expect(api.rememberProfile).toHaveBeenCalledWith('test-candidate');
  });

  it('refuses to switch to an unusable or unknown profile', async () => {
    const store = new CandidateStore(fakeApi({ getRememberedProfile: async () => 'mira-okafor' }));
    await store.init();
    store.requestSwitch('old-draft');
    store.requestSwitch('nobody');
    expect(store.selectedId).toBe('mira-okafor');
  });

  it('asks first when a screen has unsaved edits, and switches only after confirmation', async () => {
    const store = new CandidateStore(fakeApi({ getRememberedProfile: async () => 'mira-okafor' }));
    await store.init();
    let dirty = true;
    const unregister = store.registerDirtyCheck(() => dirty);
    store.requestSwitch('test-candidate');
    expect(store.pendingSwitch).toEqual({ to: 'test-candidate' });
    expect(store.selectedId).toBe('mira-okafor');
    store.cancelPendingSwitch();
    expect(store.selectedId).toBe('mira-okafor');
    store.requestSwitch('test-candidate');
    store.confirmPendingSwitch();
    await vi.waitFor(() => expect(store.selectedId).toBe('test-candidate'));
    dirty = false;
    unregister();
  });

  it('keeps the selection and warns when the choice cannot be remembered', async () => {
    const store = new CandidateStore(fakeApi({
      getRememberedProfile: async () => 'mira-okafor',
      rememberProfile: async () => { throw new Error('disk full'); },
    }));
    await store.init();
    store.requestSwitch('test-candidate');
    await vi.waitFor(() => expect(store.banner?.kind).toBe('warning'));
    expect(store.selectedId).toBe('test-candidate');
    expect(store.banner?.text).toContain('disk full');
  });

  it('can clear the selection, and does not reselect it afterwards', async () => {
    const api = fakeApi({ getRememberedProfile: async () => 'mira-okafor' });
    const store = new CandidateStore(api);
    await store.init();
    store.requestSwitch(null);
    flushSync();
    expect(store.selectedId).toBeNull();
    expect(api.rememberProfile).not.toHaveBeenCalled();
  });

  it('reports a load failure instead of selecting anything', async () => {
    const store = new CandidateStore(fakeApi({ listProfiles: async () => { throw new Error('offline'); } }));
    await store.init();
    expect(store.loadError).toBe('offline');
    expect(store.selectedId).toBeNull();
  });
});
