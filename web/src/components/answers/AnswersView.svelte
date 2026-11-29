<script lang="ts">
  import { getContext, onMount, tick } from 'svelte';
  import type { WorkspaceApi } from '../../api/types';
  import type { AnswersApi } from '../../api/answers';
  import { conflictHelp } from '../../lib/answers';
  import { AnswersStore } from '../../lib/answers.svelte';
  import type { CandidateStore } from '../../lib/candidate.svelte';
  import '../../styles/answers.css';
  import AnswerEditor from './AnswerEditor.svelte';
  import DraftBar from './DraftBar.svelte';
  import EvidencePanel from './EvidencePanel.svelte';
  import QuestionList from './QuestionList.svelte';

  let { api, profileId, jobId }: { api: Pick<WorkspaceApi, 'getAnswers'> & AnswersApi; profileId: string; jobId: string } = $props();

  const candidates = getContext<CandidateStore | undefined>('candidates');
  // The view is keyed on candidate and application, so these never change for one store.
  // svelte-ignore state_referenced_locally
  const store = new AnswersStore(api, profileId, jobId);
  const help = $derived(store.blockReason ? conflictHelp(store.blockReason) : null);
  const row = $derived(store.selected);
  const number = $derived(row ? store.rows.findIndex((r) => r.id === row.id) + 1 : 0);
  let spoken = $state('');
  let armed = $state<number | null>(null);

  $effect(() => {
    // A repeated message speaks again: `liveSeq` changes even when the words do not.
    void store.liveSeq;
    spoken = store.live;
  });

  onMount(() => {
    void store.load();
    const unregister = candidates?.registerDirtyCheck(() => store.dirty);
    const leave = (event: BeforeUnloadEvent) => {
      store.flush();
      if (store.dirty) event.preventDefault();
    };
    window.addEventListener('beforeunload', leave);
    window.addEventListener('pagehide', () => store.flush());
    return () => {
      unregister?.();
      window.removeEventListener('beforeunload', leave);
      store.destroy();
    };
  });

  async function added(kind: 'one' | 'pasted' | 'select'): Promise<void> {
    await tick();
    if (kind === 'one') document.getElementById('ans-q-text')?.focus();
    else if (kind === 'pasted' && store.selectedId) document.getElementById(`ans-tab-${store.selectedId}`)?.focus();
  }

  async function removeWithFocus(id: string): Promise<void> {
    store.remove(id);
    await tick();
    (store.selectedId ? document.getElementById(`ans-tab-${store.selectedId}`) : document.getElementById('ans-paste'))?.focus();
  }

  const when = (iso: string): string => {
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? 'earlier' : d.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  };
</script>

<div class="answers-view" data-testid="answers-view">
  <span class="vh" role="status" aria-live="polite">{spoken}</span>

  {#if store.loading}
    <p class="muted" role="status">Loading the answers</p>
  {:else if store.loadError}
    <div class="banner warn" role="alert">
      <span>The saved answers could not be loaded. {store.loadError} Nothing was changed.</span>
      <span class="banner-actions"><button class="linkbtn" onclick={() => store.load()}>Try again</button></span>
    </div>
  {:else}
    <div class="ans-bar">
      <p class="lede muted" id="ans-lede">
        Answers are saved with this application. Copy each one into the portal.
        <span data-testid="ans-state">{store.dirty ? 'You have unsaved changes.' : store.revision ? 'All changes are saved.' : 'Nothing is saved yet.'}</span>
      </p>
      <div class="save">
        {#if store.saveError}<span class="field-error" role="alert">{store.saveError}</span>{/if}
        <button class="btn primary" disabled={!store.canSave} aria-describedby="ans-save-why" onclick={() => void store.save()}>{store.saving ? 'Saving answers' : 'Save answers'}</button>
      </div>
    </div>
    <p id="ans-save-why" class="vh">
      {#if store.blockReason}Saving is blocked. {store.blockReason}{:else if !store.dirty}There is nothing new to save.{:else}Saving stores a new revision.{/if}
    </p>

    {#if help}
      <div class="banner warn conflict" role="alert" data-testid="ans-conflict">
        <div>
          <b>{help.title}. Saving is blocked.</b>
          <p>{store.blockReason}</p>
          <p>{help.steps}</p>
        </div>
        <span class="banner-actions"><button class="btn" onclick={() => void store.reloadLatest()}>Reload saved answers</button></span>
      </div>
    {/if}

    {#if !store.storageOk}
      <div class="banner warn" role="status">This browser would not keep your unsaved text for a reload. Save before you leave, or copy what you need.</div>
    {/if}

    {#each store.older as kept, i (kept.at)}
      <div class="banner" role="region" aria-label="Unsaved text kept from an earlier visit" data-testid="ans-kept">
        <span>Unsaved text from {when(kept.at)} is kept in this browser ({kept.snapshot.rows.length} {kept.snapshot.rows.length === 1 ? 'question' : 'questions'}). The saved answers have changed since.</span>
        <span class="banner-actions">
          <button class="linkbtn" onclick={() => store.useOlder(i)}>Use my kept text</button>
          {#if armed === i}
            <button class="linkbtn danger" onclick={() => { store.discardOlder(i); armed = null; }}>Discard it for good</button>
            <button class="linkbtn" onclick={() => (armed = null)}>Keep it</button>
          {:else}
            <button class="linkbtn" onclick={() => (armed = i)}>Discard</button>
          {/if}
        </span>
      </div>
    {/each}

    {#if store.removed}
      <div class="banner" role="status">
        <span>Question removed. It is gone from the saved answers only when you save.</span>
        <span class="banner-actions"><button class="linkbtn" onclick={() => store.undoRemove()}>Undo</button></span>
      </div>
    {/if}

    <div class="answers-grid">
      <div class="col-list">
        <QuestionList {store} onadded={added} />
        <DraftBar {store} />
      </div>
      <div class="col-editor">
        {#if row}
          <AnswerEditor {store} {row} {number} onremove={() => void removeWithFocus(row.id)} />
        {:else}
          <div class="empty">
            <h2>No questions yet</h2>
            <p class="muted">Paste the questions from the application form on the left, or add one at a time. Then draft, write and save your answers here.</p>
          </div>
        {/if}
      </div>
      <div class="col-side"><EvidencePanel {store} {row} /></div>
    </div>
  {/if}
</div>
