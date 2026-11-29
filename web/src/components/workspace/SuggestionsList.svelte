<script lang="ts">
  import { tick } from 'svelte';
  import { shortcuts } from '../../lib/shortcuts.svelte';
  import { keyEvent, progress } from '../../lib/suggestions';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';
  import SuggestionCard from './SuggestionCard.svelte';

  let { store, pageLimit }: { store: WorkspaceStore; pageLimit: number | null } = $props();

  let list: HTMLElement;
  const counts = $derived(progress(store.cards));

  const cardOf = (el: Element | null) => el?.closest<HTMLElement>('article.claim[data-number]') ?? null;
  const typing = (el: EventTarget | null) =>
    el instanceof HTMLElement && el.matches('input, textarea, select, [contenteditable="true"]');

  /** J/K move between cards; A/E/D/U act on the focused card only; Esc backs out of a step. */
  function onKeydown(event: KeyboardEvent): void {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const card = cardOf(event.target as Element);
    if (!card) return;
    const number = Number(card.dataset.number);
    if (event.key === 'Escape') {
      const back = keyEvent(store.card(number).phase, 'Escape');
      if (back) {
        event.preventDefault();
        event.stopPropagation();
        store.dispatch(number, back);
      }
      return;
    }
    // "Turn off single-key shortcuts" in Settings (WCAG 2.1.4): J/K/A/E/D/U do nothing.
    if (!shortcuts.singleKeys || typing(event.target) || event.key.length !== 1) return;
    const key = event.key.toLowerCase();
    if (key === 'j' || key === 'k') {
      event.preventDefault();
      const cards = [...list.querySelectorAll<HTMLElement>('article.claim[data-number]')];
      const i = cards.indexOf(card);
      cards[Math.min(cards.length - 1, Math.max(0, i + (key === 'j' ? 1 : -1)))]?.focus();
      return;
    }
    const action = keyEvent(store.card(number).phase, key);
    if (action) {
      event.preventDefault();
      store.dispatch(number, action);
    }
  }

  // Move focus where the store asks: the confirm group, the field, a named action, or the card.
  $effect(() => {
    const request = store.focus;
    if (!request) return;
    void tick().then(() => {
      const card = list?.querySelector<HTMLElement>(`article.claim[data-number="${request.number}"]`);
      if (!card) return;
      const t = request.target;
      const el =
        t.kind === 'group' ? card.querySelector<HTMLElement>('[data-group]')
        : t.kind === 'field' ? card.querySelector<HTMLElement>('.invalid input, [aria-invalid="true"], textarea, select')
        : t.kind === 'action' ? card.querySelector<HTMLElement>(`[data-act="${t.act}"]`)
        : null;
      (el ?? card).focus({ preventScroll: false });
    });
  });
</script>

<div class="progress-line"><span>Suggested additions are questions. Nothing enters a document until you say it is true.</span></div>
<div class="progress-line">
  <strong id="rev-count">{counts.text}</strong>
  {#if shortcuts.singleKeys}<span aria-hidden="true"><kbd>J</kbd> <kbd>K</kbd> move</span>{/if}
</div>
<div class="meter" aria-hidden="true" style={`grid-template-columns: repeat(${Math.max(1, store.cards.length)}, 1fr)`}>
  {#each store.cards as c (c.number)}<i class:on={c.phase !== 'pending' && c.phase !== 'editing' && c.phase !== 'planning' && c.phase !== 'confirming' && c.phase !== 'accepting'}></i>{/each}
</div>
{#if store.cards.length === 0}
  <p class="muted">This draft has no suggested additions. Older drafts were made before suggestions existed.</p>
{/if}
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<ol class="claims" aria-label="Suggested additions" aria-describedby="sg-keys" bind:this={list} onkeydown={onKeydown}>
  {#each store.cards as c (c.number)}
    <li><SuggestionCard {store} number={c.number} {pageLimit} /></li>
  {/each}
</ol>
<p class="vh" id="sg-keys">On a focused suggestion: J and K move, A marks it true, E edits the wording, D dismisses, U restores or undoes. Escape cancels a step.</p>
<p class="vh" aria-live="polite" id="claims-live">{#key store.liveSeq}{store.live}{/key}</p>
