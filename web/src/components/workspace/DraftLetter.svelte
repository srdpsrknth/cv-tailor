<script lang="ts">
  import { tick } from 'svelte';
  import type { CoverLetterEstimate } from '../../api/generated';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';

  /**
   * The Letter tab of a "CV only" application: its run kept the valid CV when the cover letter
   * failed its checks. This offers "Draft cover letter (paid, about $X)" behind the usual confirm
   * group; only "Start paid draft" sends `confirm_paid`. The letter is drafted from the saved
   * posting and profile snapshot, so it matches the CV, and saved beside it. The CV is unchanged.
   */
  let { store, shown = true }: { store: WorkspaceStore; shown?: boolean } = $props();

  const detail = $derived(store.detail!);
  const reason = $derived(typeof detail.manifest?.cover_letter_error === 'string' ? detail.manifest.cover_letter_error : null);
  let estimate = $state<CoverLetterEstimate | null>(null);
  let estimateError = $state<string | null>(null);
  let confirming = $state(false);
  let drafting = $state(false);
  let problem = $state<string | null>(null);
  let group = $state<HTMLElement | undefined>();
  let status = $state<HTMLElement | undefined>();

  const money = (value: number) => `$${value < 0.01 ? value.toFixed(4) : value.toFixed(2)}`;
  const about = $derived(estimate ? `about ${money((estimate.cost_usd.low + estimate.cost_usd.high) / 2)}` : null);

  let asked = false;
  $effect(() => {
    if (!shown || asked) return;
    asked = true;
    store.api.coverLetterEstimate(store.profileId, store.jobId).then(
      (value) => { estimate = value; },
      (error) => { estimateError = error instanceof Error ? error.message : 'The cost could not be estimated.'; },
    );
  });

  async function ask(): Promise<void> {
    confirming = true;
    problem = null;
    await tick();
    group?.focus();
    store.say('This draft is paid. Review the cost, then choose Start paid draft, or Cancel.');
  }

  async function back(): Promise<void> {
    confirming = false;
    await tick();
    document.getElementById('draftletter-open')?.focus();
  }

  async function start(): Promise<void> {
    drafting = true;
    problem = null;
    store.say('Drafting the cover letter. This can take a minute.');
    await tick();
    status?.focus();
    try {
      const result = await store.api.draftCoverLetter(store.profileId, store.jobId, { confirm_paid: true });
      store.say(`Cover letter saved: ${result.cover_letter_page_count} page, ${result.cover_letter_words} words. It cost ${money(result.cost_usd)}.`);
      confirming = false;
      await store.load();
    } catch (error) {
      problem = `${error instanceof Error ? error.message : 'The cover letter could not be drafted.'} Calls already made are billed and counted in the month's spend. The CV is unchanged.`;
      store.say(`The cover letter was not saved. ${problem}`);
    } finally {
      drafting = false;
    }
    await tick();
    group?.focus();
  }
</script>

<div class="draftcv empty-state" data-draftletter>
  <h2 id="draftletter-title">No cover letter for this application yet</h2>
  <p>The CV passed its checks, but the cover letter did not after three attempts, so the CV was kept and saved without one.</p>
  {#if reason}<p class="muted small" data-reason>Why: {reason}</p>{/if}
  {#if !confirming}
    <p class="muted small">Drafting it uses this application's saved posting and the profile the CV was made from, so the letter matches the CV. The CV is not changed.</p>
    {#if estimateError}
      <p class="err" role="alert">Drafting is unavailable: {estimateError} Nothing was changed.</p>
      <button class="btn" id="draftletter-open" disabled aria-describedby="draftletter-why">Draft cover letter (paid, cost unknown)</button>
      <span class="vh" id="draftletter-why">Disabled because the cost could not be estimated.</span>
    {:else}
      <button class="btn primary" id="draftletter-open" data-act="draft-letter" disabled={!estimate} onclick={ask}>
        Draft cover letter (paid{about ? `, ${about}` : ''})
      </button>
      {#if !estimate}<span class="muted small" role="status">Estimating the cost</span>{/if}
    {/if}
  {:else if estimate}
    <div class="confirm" role="group" tabindex="-1" bind:this={group} data-group aria-labelledby="draftletter-lead" aria-describedby="draftletter-desc">
      <p id="draftletter-desc"><b id="draftletter-lead">This draft is paid.</b> It sends your profile ({store.profileId}) and the saved posting to {estimate.provider} ({estimate.model}).
        Estimated {money(estimate.cost_usd.low)} to {money(estimate.cost_usd.high)}, in {estimate.calls.min} to {estimate.calls.max} calls.</p>
      {#if problem}<p class="err" role="alert">{problem}</p>{/if}
      {#if drafting}
        <p class="muted small" role="status" tabindex="-1" bind:this={status}>Drafting and checking the cover letter. This can take a minute.</p>
      {:else}
        <div class="acts">
          <button class="btn primary" data-act="draft-letter-go" onclick={start}>Start paid draft</button>
          <button class="btn quiet" data-act="draft-letter-no" onclick={back}>Cancel</button>
        </div>
      {/if}
    </div>
  {/if}
</div>
