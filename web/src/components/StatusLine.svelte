<script lang="ts">
  import { onMount } from 'svelte';
  import type { StatusLine } from '../api/types';
  import { hiddenSegments, type Segment } from '../lib/fit';

  let {
    stage,
    status,
    onShowShortcuts,
  }: { stage: string; status: StatusLine | null; onShowShortcuts: () => void } = $props();

  const money = (value: number) => `$${value.toFixed(2)}`;
  /** How sure the month's figure is: the provider's own charges, or priced from token counts. */
  const BASIS: Record<string, string> = { estimated: ', estimated', mixed: ', partly estimated' };
  let bar: HTMLElement;

  /** Hide the lowest-priority segments until the rest fit. The shortcuts hint (priority 0) always stays. */
  function fit(): void {
    const items = [...bar.querySelectorAll<HTMLElement>('[data-pri]')];
    items.forEach((el) => { el.hidden = false; });
    const segments: Segment[] = items.map((el) => ({
      id: el.dataset.seg ?? '',
      priority: Number(el.dataset.pri),
      width: el.offsetWidth,
    }));
    const hidden = hiddenSegments(segments, bar.clientWidth - parseFloat(getComputedStyle(bar).paddingInline) * 2);
    items.forEach((el) => { el.hidden = hidden.has(el.dataset.seg ?? ''); });
  }

  onMount(() => {
    let frame = 0;
    const queue = () => {
      if (!frame) frame = requestAnimationFrame(() => { frame = 0; fit(); });
    };
    const mutations = new MutationObserver(queue);
    mutations.observe(bar, { childList: true, characterData: true, subtree: true });
    addEventListener('resize', queue);
    void document.fonts?.ready.then(queue);
    fit();
    return () => {
      mutations.disconnect();
      removeEventListener('resize', queue);
      if (frame) cancelAnimationFrame(frame);
    };
  });
</script>

<div class="status" role="region" aria-label="Status" aria-live="off" bind:this={bar}>
  <span class="live" data-seg="stage" data-pri="3">{stage}</span>
  {#each status?.sync_notices ?? [] as notice, i (i)}
    <!-- S5: the other device runs another app version, or is rendering this application. -->
    <span class="sync-warn" data-seg={`sync${i}`} data-pri="1" title={notice}>Other device: {notice}</span>
  {/each}
  {#if status?.cv_pages}
    <span data-seg="pages" data-pri="1">CV <b class="num">{status.cv_pages.count} / {status.cv_pages.limit}</b> pages</span>
  {/if}
  {#if status && status.lines_spare !== null}
    <span data-seg="spare" data-pri="2"><b class="num">{status.lines_spare}</b> lines spare</span>
  {/if}
  {#if status && status.letter_words !== null}
    <span data-seg="words" data-pri="4">Letter <b class="num">{status.letter_words}</b> words</span>
  {/if}
  {#if status && status.run_cost_usd !== null}
    <span data-seg="run" data-pri="5">This run <b class="num">{money(status.run_cost_usd)}</b></span>
  {/if}
  {#if status}
    <!-- Every paid call this month: runs, regenerations and drafts (WP12). -->
    <span data-seg="month" data-pri="6" title="Every paid call this month: generation, regeneration, and drafts of suggested additions and portal answers">All paid calls in {status.month_label} <span><b class="num">{money(status.month_spend_usd)}</b>{BASIS[status.month_basis ?? ''] ?? ''}</span></span>
  {/if}
  <button class="muted shortcuts" data-seg="keys" data-pri="0" onclick={onShowShortcuts}><kbd>?</kbd> shortcuts</button>
</div>

<style>
  .sync-warn { color: var(--warn); font-weight: 600; }
</style>
