<script lang="ts">
  import { dollars } from '../../lib/answers';
  import type { AnswersStore } from '../../lib/answers.svelte';

  let { store }: { store: AnswersStore } = $props();

  let group = $state<HTMLElement | null>(null);
  let trigger = $state<HTMLButtonElement | null>(null);
  const estimate = $derived(store.estimateCurrent);
  const chosen = $derived(store.toDraft.length);
  const cost = $derived(estimate?.cost_usd != null ? `about ${dollars(estimate.cost_usd)}` : null);
  const label = $derived.by(() => {
    if (!chosen) return 'Draft selected answers (paid)';
    if (estimate) return cost ? `Draft selected answers (paid, ${cost})` : 'Draft selected answers (paid, price not verified)';
    return 'Draft selected answers (paid, estimating the cost)';
  });
  const why = $derived.by(() => {
    if (!chosen) return 'Tick at least one question with text to draft. Questions marked "enter manually" are never drafted.';
    if (store.estimate?.error && !estimate) return `The cost could not be estimated: ${store.estimate.error}`;
    if (estimate?.problems.length) return estimate.problems.join(' ');
    return null;
  });

  // Opening the group moves focus to it; closing returns focus to the button that opened it.
  let wasOpen = false;
  $effect(() => {
    if (store.confirmOpen) {
      wasOpen = true;
      queueMicrotask(() => group?.focus());
    } else if (wasOpen) {
      wasOpen = false;
      trigger?.focus();
    }
  });

  function onKey(event: KeyboardEvent): void {
    if (event.key === 'Escape' && store.confirmOpen) {
      event.stopPropagation();
      store.cancelDraft();
    }
  }
</script>

<svelte:window onkeydown={onKey} />

<section class="ans-draft" aria-labelledby="ans-draft-h">
  <h2 id="ans-draft-h">Draft with AI</h2>
  <fieldset class="picks">
    <legend>Questions to include</legend>
    {#each store.rows as row, i (row.id)}
      <label class="pick" class:off={row.manual_only}>
        <input type="checkbox" checked={row.include && !row.manual_only} disabled={row.manual_only || !row.text.trim()}
          onchange={(e) => store.update(row.id, { include: e.currentTarget.checked })} />
        <span><span class="num">{i + 1}.</span> {row.manual_only ? `Enter manually, never drafted` : row.text.trim() || 'No question text yet'}</span>
      </label>
    {:else}
      <p class="muted small">Add questions to draft them.</p>
    {/each}
  </fieldset>

  <button class="btn primary" bind:this={trigger} disabled={!!why || !estimate || store.draftBusy || store.confirmOpen} aria-describedby="ans-draft-why"
    onclick={() => store.requestDraft()}>{label}</button>
  <p id="ans-draft-why" class="muted small">
    {#if why}{why}{:else}Nothing is sent until you confirm. Drafts never replace text you typed.{/if}
  </p>

  {#if store.confirmOpen && estimate}
    <div class="confirm" role="group" aria-labelledby="ans-confirm-h" tabindex="-1" bind:this={group}>
      <h3 id="ans-confirm-h">Confirm paid drafting</h3>
      <p>
        This sends your {estimate.to_draft} selected {estimate.to_draft === 1 ? 'question' : 'questions'}, your saved profile and the posting to
        <b>{estimate.model}</b>.
        {#if cost}It costs {cost}.{:else}The price of this model is not verified, so the cost is not estimated.{/if}
        {#if estimate.cost_cap_usd != null}Your cost cap is {dollars(estimate.cost_cap_usd)}.{/if}
      </p>
      <p class="muted small">Press Escape to cancel. Nothing has been sent.</p>
      <div class="row">
        <button class="btn primary" onclick={() => void store.confirmDraft()}>Confirm and draft</button>
        <button class="btn" onclick={() => store.cancelDraft()}>Cancel</button>
      </div>
    </div>
  {/if}

  {#if store.draftBusy}<p role="status" class="busy">Drafting. Your answers are not changed until the drafts arrive.</p>{/if}
  {#if store.draftError}<p class="field-error" role="alert">{store.draftError}</p>{/if}
  {#if store.draftCost}<p class="muted small">Drafting cost {store.draftCost}.</p>{/if}
  {#each store.draftNotes as note (note)}<p class="muted small">{note}</p>{/each}
</section>
