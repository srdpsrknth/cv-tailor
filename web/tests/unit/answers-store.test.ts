import { describe, expect, it, vi } from 'vitest';
import { createAnswersMock } from '../../src/api/answers-mock';
import { ApiError } from '../../src/api/http';
import { AnswersStore } from '../../src/lib/answers.svelte';
import { keptKey } from '../../src/lib/answers';

const wait = async () => {};
const memory = () => {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
  };
};

function make(scenario?: string, storage = memory()) {
  const mock = createAnswersMock(scenario, wait);
  const store = new AnswersStore(mock as never, 'analyst_a', 'job1', storage, 0);
  return { store, api: mock, storage };
}

async function loaded(scenario?: string, storage = memory()) {
  const made = make(scenario, storage);
  await made.store.load();
  return made;
}

async function pasteTwo(store: AnswersStore) {
  expect(await store.addPasted('Why us?\n\nWhat do you know about dbt?')).toBe(true);
}

describe('answers store: editing', () => {
  it('adds pasted questions in one batch and one at a time, up to the server limit', async () => {
    const { store } = await loaded();
    await pasteTwo(store);
    expect(store.rows.map((r) => r.text)).toEqual(['Why us?', 'What do you know about dbt?']);
    expect(store.maxQuestions).toBe(12);
    store.addOne();
    expect(store.rows).toHaveLength(3);
    while (!store.atQuestionLimit) store.addOne();
    expect(store.addOne()).toBeNull();
    expect(store.addError).toMatch(/up to 12 questions/);
    expect(await store.addPasted('One more')).toBe(false);
    expect(store.addError).toMatch(/None were added|No questions|limit/);
    expect(store.rows).toHaveLength(12);
  });

  it('refuses a paste that would pass the limit and adds none of it', async () => {
    const { store } = await loaded();
    for (let i = 0; i < 11; i += 1) store.addOne();
    expect(await store.addPasted('A\n\nB')).toBe(false);
    expect(store.rows).toHaveLength(11);
    expect(store.addError).toMatch(/None were added/);
  });

  it('limits public sources to the server figure and validates them through the API', async () => {
    const { store } = await loaded();
    expect(store.maxSources).toBe(8);
    expect(await store.addSource('ftp://x', 'text')).toBe(false);
    expect(store.addError).toMatch(/HTTP or HTTPS/);
    for (let i = 0; i < 8; i += 1) expect(await store.addSource(`https://e.com/${i}`, 's')).toBe(true);
    expect(await store.addSource('https://e.com/9', 's')).toBe(false);
    expect(store.addError).toMatch(/up to 8 public sources/);
  });

  it('a removed question can be brought back where it was', async () => {
    const { store } = await loaded();
    await pasteTwo(store);
    const first = store.rows[0].id;
    store.remove(first);
    expect(store.rows).toHaveLength(1);
    store.undoRemove();
    expect(store.rows.map((r) => r.id)[0]).toBe(first);
  });

  it('marking a question manual takes it out of drafting', async () => {
    const { store } = await loaded();
    await pasteTwo(store);
    store.setManual(store.rows[1].id, true);
    expect(store.toDraft.map((r) => r.text)).toEqual(['Why us?']);
  });
});

describe('answers store: paid drafting', () => {
  it('never drafts without the confirm step, and sends confirm_paid only from it', async () => {
    const { store, api } = await loaded();
    const draft = vi.spyOn(api, 'draftAnswers');
    await pasteTwo(store);
    await store.confirmDraft();
    expect(draft).not.toHaveBeenCalled();
    await vi.waitFor(() => expect(store.estimateCurrent).not.toBeNull());
    expect(store.requestDraft()).toBe(true);
    expect(store.confirmOpen).toBe(true);
    store.cancelDraft();
    expect(draft).not.toHaveBeenCalled();
    store.requestDraft();
    await store.confirmDraft();
    expect(draft).toHaveBeenCalledTimes(1);
    expect(store.rows[0].answer).toMatch(/dbt project/);
    expect(store.draftCost).toMatch(/USD/);
  });

  it('drafts wait as suggestions where text was typed, and show needs-facts', async () => {
    const { store } = await loaded();
    await store.addPasted('Why us?\n\nWould you relocate?');
    store.update(store.rows[0].id, { answer: 'Typed by me' });
    await vi.waitFor(() => expect(store.estimateCurrent).not.toBeNull());
    store.requestDraft();
    await store.confirmDraft();
    expect(store.rows[0]).toMatchObject({ answer: 'Typed by me' });
    expect(store.rows[0].suggestion).toMatch(/dbt project/);
    expect(store.rows[1].draft?.status).toBe('needs_facts');
    store.useDraft(store.rows[0].id);
    expect(store.rows[0].answer).toMatch(/dbt project/);
  });

  it('a failed draft leaves every answer as it was', async () => {
    const { store, api } = await loaded();
    await pasteTwo(store);
    store.update(store.rows[0].id, { answer: 'keep me' });
    await vi.waitFor(() => expect(store.estimateCurrent).not.toBeNull());
    vi.spyOn(api, 'draftAnswers').mockRejectedValue(new ApiError(502, 'draft_failed', 'The provider is unavailable.'));
    store.requestDraft();
    await store.confirmDraft();
    expect(store.draftError).toMatch(/unavailable.*unchanged/);
    expect(store.rows[0].answer).toBe('keep me');
    expect(store.draftBusy).toBe(false);
  });

  it('will not open the confirm group when the estimate reports a problem', async () => {
    const { store, api } = await loaded();
    vi.spyOn(api, 'estimateAnswers').mockResolvedValue({ questions: 1, to_draft: 1, manual: 0, input_tokens: 1, output_tokens: 1, cost_usd: null, priced: false, model: 'm', cost_cap_usd: null, problems: ['The application has no usable saved posting.'] });
    await store.addPasted('Why us?');
    await vi.waitFor(() => expect(store.estimateCurrent).not.toBeNull());
    expect(store.requestDraft()).toBe(false);
  });
});

describe('answers store: saving and conflicts', () => {
  it('saves against the loaded revision and then reads as saved', async () => {
    const { store, api } = await loaded();
    const save = vi.spyOn(api, 'saveAnswers');
    await pasteTwo(store);
    store.update(store.rows[0].id, { answer: 'Because.' });
    expect(store.dirty).toBe(true);
    expect(await store.save()).toBe(true);
    expect(save.mock.calls[0][2]).toMatchObject({ expected_revision: null, answers: { [store.rows[0].id]: 'Because.' } });
    expect(store.dirty).toBe(false);
    expect(store.revision).toBe('r2');
    store.update(store.rows[0].id, { answer: 'Because, again.' });
    await store.save();
    expect(save.mock.calls[1][2]).toMatchObject({ expected_revision: 'r2' });
  });

  it.each([
    ['answers-diverged', /diverged/],
    ['answers-sync-conflict', /sync conflict/],
    ['answers-incomplete', /incomplete or still syncing/],
  ])('%s blocks saving from the first screen and says why', async (scenario, message) => {
    const { store, api } = await loaded(scenario);
    const save = vi.spyOn(api, 'saveAnswers');
    store.addOne();
    store.update(store.rows[0].id, { text: 'Q', answer: 'typed' });
    expect(store.blockReason).toMatch(message);
    expect(store.canSave).toBe(false);
    expect(await store.save()).toBe(false);
    expect(save).not.toHaveBeenCalled();
    expect(store.rows[0].answer).toBe('typed');
  });

  it('a 409 blocks saving, keeps the text and offers it back after a reload', async () => {
    const storage = memory();
    const { store, api } = await loaded('answers-seeded', storage);
    // Another device saved first.
    await api.saveAnswers('p', 'j', { expected_revision: 'r1', questions: [{ id: 'seed1', text: 'Why?' }], answers: { seed1: 'Theirs' }, public_sources: [] });
    store.update('seed1', { answer: 'Mine, not yet saved' });
    expect(await store.save()).toBe(false);
    expect(store.conflict).toMatch(/changed since you opened them/);
    expect(store.canSave).toBe(false);
    expect(store.rows[0].answer).toBe('Mine, not yet saved');

    await store.reloadLatest();
    expect(store.conflict).toBeNull();
    expect(store.rows[0].answer).toBe('Theirs');
    expect(store.older).toHaveLength(1);
    expect(store.older[0].snapshot.rows[0].answer).toBe('Mine, not yet saved');
    store.update('seed1', { answer: 'Theirs, edited' });
    store.useOlder(0);
    expect(store.rows[0].answer).toBe('Mine, not yet saved');
    // The work this replaced is kept too, never dropped.
    expect(store.older).toHaveLength(1);
    expect(store.older[0].snapshot.rows[0].answer).toBe('Theirs, edited');
  });

  it('a save that reports warnings keeps the old revision and the typed text', async () => {
    const { store, api } = await loaded('answers-seeded');
    vi.spyOn(api, 'saveAnswers').mockResolvedValue({ revision: 'r9', warnings: ['Answer edits diverged. Both histories are preserved.'] });
    store.update('seed1', { answer: 'x' });
    expect(await store.save()).toBe(false);
    expect(store.revision).toBe('r1');
    expect(store.blockReason).toMatch(/diverged/);
    expect(store.dirty).toBe(true);
  });

  it('other save failures keep the text and say so', async () => {
    const { store, api } = await loaded('answers-seeded');
    vi.spyOn(api, 'saveAnswers').mockRejectedValue(new ApiError(422, 'validation_error', 'The request was not valid.'));
    store.update('seed1', { answer: 'x' });
    expect(await store.save()).toBe(false);
    expect(store.saveError).toMatch(/still here/);
    expect(store.blockReason).toBeNull();
  });
});

describe('answers store: nothing typed is lost on reload', () => {
  it('puts unsaved text back for the same saved revision and clears it after a save', async () => {
    const storage = memory();
    const first = await loaded('answers-seeded', storage);
    first.store.update('seed1', { answer: 'Half written' });
    first.store.flush();
    expect(storage.data.has(keptKey('analyst_a', 'job1'))).toBe(true);

    const second = await loaded('answers-seeded', storage);
    // The mock server is a new instance but reports the same revision.
    expect(second.store.rows[0].answer).toBe('Half written');
    expect(second.store.dirty).toBe(true);
    expect(second.store.live).toMatch(/put back/);
    expect(await second.store.save()).toBe(true);
    expect(storage.data.has(keptKey('analyst_a', 'job1'))).toBe(false);
  });

  it('keeps drafts that are waiting too, so a paid draft is not lost', async () => {
    const storage = memory();
    const first = await loaded('answers-seeded', storage);
    first.store.update('seed1', { answer: 'Mine' });
    await vi.waitFor(() => expect(first.store.estimateCurrent).not.toBeNull());
    first.store.requestDraft();
    await first.store.confirmDraft();
    first.store.flush();
    const second = await loaded('answers-seeded', storage);
    expect(second.store.rows[0].suggestion).toMatch(/dbt project/);
  });

  it('works with browser storage unavailable', async () => {
    const broken = { getItem: () => { throw new Error('no'); }, setItem: () => { throw new Error('no'); }, removeItem: () => { throw new Error('no'); } };
    const { store } = await loaded('answers-seeded', broken as never);
    store.update('seed1', { answer: 'x' });
    store.flush();
    expect(store.storageOk).toBe(false);
    expect(store.rows[0].answer).toBe('x');
  });
});
