<script lang="ts">
  import { tick } from 'svelte';
  import type { NewAppStore } from '../../lib/newapp.svelte';
  import { cacheLine, capLine, freshnessLine, isFree, modelsUsed, rangeLabel, scaleBand, triggerLabel } from '../../lib/estimate';
  import { moneyShort } from '../../lib/newapp';

  let { store }: { store: NewAppStore } = $props();

  const estimate = $derived(store.estimate);
  const band = $derived(estimate ? scaleBand(estimate) : null);
  const blocker = $derived(store.blocker);
  let group: HTMLElement | undefined = $state();
  let trigger: HTMLButtonElement | undefined = $state();

  async function open(): Promise<void> {
    store.openConfirm();
    await tick();
    // Focus lands on the confirm group, never on the paid button (DESIGN_SYSTEM: confirm group).
    group?.focus();
  }
  async function back(): Promise<void> {
    store.closeConfirm();
    await tick();
    trigger?.focus();
  }
  function onKey(event: KeyboardEvent): void {
    if (event.key === 'Escape') {
      event.preventDefault();
      void back();
    }
  }
  const dataSent = $derived(`your profile (${store.profileId}) and this posting (${(store.reading?.characters ?? store.text.length).toLocaleString('en-GB')} characters), plus your saved writing voice and guidance if you have them`);
</script>

<div class="na-block" id="np-before">
  <h2>Before you run</h2>

  {#if store.estimateStatus === 'offline'}
    <div class="banner warn" role="alert">
      <span>Cannot reach the CV Tailor server, so there is no estimate yet. Nothing was sent.</span>
      <button class="linkbtn" onclick={() => void store.reconnect()}>Try again</button>
    </div>
  {:else if store.estimateStatus === 'error'}
    <div class="banner warn" role="alert"><span>The estimate could not be made. {store.estimateError || store.readingError}</span></div>
  {:else if estimate}
    <div class="na-est" aria-busy={store.estimateStatus === 'loading'}>
      <p>
        <span class="num na-range">{rangeLabel(estimate.expected_cost_usd.low, estimate.expected_cost_usd.high)}</span>
        <span class="muted">{isFree(estimate) ? 'stored result, no provider call' : 'estimated for this posting and profile'}</span>
      </p>
      {#if band && estimate.cap.usd}
        <div class="na-scale" role="img" aria-label={`Estimate against the cap: ${rangeLabel(estimate.cost_usd.low, estimate.cost_usd.high)} of ${moneyShort(estimate.cap.usd)}`}>
          <div class="axis"></div>
          <div class="band" style={`left:${band.left}%;width:${band.width}%`}></div>
          <div class="capmark"></div>
          <span class="t" style="left:0;transform:none">$0</span>
          <span class="t r" style="left:100%">cap {moneyShort(estimate.cap.usd)}</span>
        </div>
      {/if}
      <p class="na-line">{cacheLine(estimate)}</p>
      <p class="na-line">{capLine(estimate)}</p>
      <p class="na-line" class:warn={estimate.prices.stale}>{freshnessLine(estimate)}</p>
      {#if estimate.notes.length}
        <details class="na-notes">
          <summary>How this is estimated</summary>
          <ul>{#each estimate.notes as note (note)}<li>{note}</li>{/each}</ul>
        </details>
      {/if}
    </div>
  {:else if store.estimateStatus === 'loading'}
    <p class="muted" role="status">Working out the estimate.</p>
  {:else}
    <p class="muted">Paste a posting to see what a draft would cost. Reading and estimating are free.</p>
  {/if}

  {#if store.confirming && estimate}
    <!-- Esc backs out of the confirm step (DESIGN_SYSTEM: interaction rules); the group itself is the focus target. -->
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <div
      class="confirm"
      role="group"
      tabindex="-1"
      data-group
      bind:this={group}
      aria-labelledby="np-confirm-lead"
      aria-describedby="np-confirm-desc"
      onkeydown={onKey}
    >
      <p id="np-confirm-desc">
        <b id="np-confirm-lead">{isFree(estimate) ? 'This run should be free.' : 'This run is paid.'}</b>
        It sends {dataSent} to {estimate.provider ?? 'the configured provider'} for {modelsUsed(estimate).join(', ') || 'the configured model'}.
        {#if isFree(estimate)}A stored draft would be reused, so no model is called.{:else}
          Estimated {rangeLabel(estimate.expected_cost_usd.low, estimate.expected_cost_usd.high)}.{/if}
        {#if estimate.cap.configured && estimate.cap.usd}It stops if it would pass the {moneyShort(estimate.cap.usd)} cap.{:else}No cost cap is set.{/if}
        {#if !isFree(estimate)}{estimate.cache.hit ? '' : 'The cache has no match for this request.'}{/if}
      </p>
      <div class="acts">
        <button class="btn primary" data-act="start" disabled={blocker !== null || store.busy} onclick={() => void store.startPaid()}>{isFree(estimate) ? 'Start draft' : 'Start paid draft'}</button>
        <button class="btn quiet" data-act="back" onclick={() => void back()}>Back to edit</button>
      </div>
    </div>
  {:else}
    <div class="na-trigger">
      <button
        class="btn primary"
        bind:this={trigger}
        disabled={blocker !== null}
        aria-describedby={blocker ? 'np-blocker' : undefined}
        onclick={() => void open()}
      >{estimate ? triggerLabel(estimate) : 'Draft CV and cover letter (paid)'}</button>
      {#if blocker}<p class="na-line" id="np-blocker">{blocker}</p>{/if}
    </div>
  {/if}

  {#if store.startError}<div class="banner warn" role="alert"><span>{store.startError}</span></div>{/if}
</div>
