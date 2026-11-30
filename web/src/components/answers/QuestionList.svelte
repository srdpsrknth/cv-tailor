<script lang="ts">
  import { STATUS_LABEL, questionStatus } from '../../lib/answers';
  import type { AnswersStore } from '../../lib/answers.svelte';
  import { tabKeys } from '../../lib/tabs';

  let { store, onadded }: { store: AnswersStore; onadded: (kind: 'one' | 'pasted' | 'select') => void } = $props();

  let pasted = $state('');
  let adding = $state(false);

  async function addPasted(): Promise<void> {
    adding = true;
    const ok = await store.addPasted(pasted);
    adding = false;
    if (ok) {
      pasted = '';
      onadded('pasted');
    }
  }
</script>

<section class="ans-list" aria-labelledby="ans-list-h">
  <h2 id="ans-list-h">Questions <span class="num muted">{store.rows.length} of {store.maxQuestions}</span></h2>

  {#if store.rows.length}
    <div class="qlist" role="tablist" aria-orientation="vertical" aria-label="Portal questions" use:tabKeys={(id: string) => { store.select(id); onadded('select'); }}>
      {#each store.rows as row, i (row.id)}
        {@const status = questionStatus(row)}
        <button role="tab" id={`ans-tab-${row.id}`} data-tab={row.id} data-status={status} aria-selected={store.selectedId === row.id}
          aria-controls="ans-editor" tabindex={store.selectedId === row.id ? 0 : -1} onclick={() => store.select(row.id)}>
          <span class="qn">Question {i + 1}, {STATUS_LABEL[status]}</span>
          <span class="qt">{row.text.trim() || 'No question text yet'}</span>
        </button>
      {/each}
    </div>
  {:else}
    <p class="muted">No questions yet. Paste the questions from the application form, or add one.</p>
  {/if}

  <div class="add">
    <label for="ans-paste">Paste questions from the portal</label>
    <textarea id="ans-paste" rows="4" bind:value={pasted} aria-describedby="ans-paste-hint"></textarea>
    <p id="ans-paste-hint" class="muted small">Separate questions with a blank line.</p>
    <div class="row">
      <button class="btn" disabled={!pasted.trim() || adding || store.atQuestionLimit} onclick={addPasted}>Add pasted questions</button>
      <button class="btn quiet" disabled={store.atQuestionLimit} onclick={() => { if (store.addOne()) onadded('one'); }}>Add one question</button>
    </div>
    {#if store.atQuestionLimit}<p class="muted small">This sheet holds up to {store.maxQuestions} questions.</p>{/if}
    {#if store.addError}<p class="field-error" role="alert">{store.addError}</p>{/if}
  </div>
</section>
