<script lang="ts">
  import { onDestroy, onMount, tick } from 'svelte';
  import type { Estimate, RunEvent, RunStatus } from '../../api/generated';
  import { ApiError } from '../../api/http';
  import { watchRun, type RunWatch, type WatchState } from '../../lib/runwatch';
  import RunContact from './RunContact.svelte';
  import { aboutCost, capLine, failureMessage, progressLine, rangeLabel, whoGetsIt, type RunPhase } from '../../lib/regenerate';
  import { workspaceHref } from '../../lib/routes';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';

  /**
   * "Regenerate (paid, about $X)" in Profile changes. A regeneration is a new, charged draft:
   * the cache is never used. The button opens a confirm group (focus goes to the group, not to
   * the paid button); only "Start paid regeneration" sends `confirm_paid`. Progress comes from the
   * run's event stream, the same one the New application screen uses.
   */
  let { store }: { store: WorkspaceStore } = $props();

  const detail = $derived(store.detail!);
  let estimate = $state<Estimate | null>(null);
  let estimateError = $state<string | null>(null);
  let posting = $state('');
  let confirming = $state(false);
  let phase = $state<RunPhase>('idle');
  let stage = $state('');
  let runId = $state<string | null>(null);
  let newJob = $state<string | null>(null);
  let problem = $state<string | null>(null);
  let group = $state<HTMLElement | undefined>();
  let heading = $state<HTMLElement | undefined>();
  let watch: RunWatch | null = null;
  let contact = $state<WatchState>('live');
  let settled = false;

  const about = $derived(estimate ? aboutCost(estimate) : null);
  const busy = $derived(phase === 'running' || phase === 'cancelling');

  const country = $derived(typeof detail.manifest?.work_country === 'string' ? (detail.manifest.work_country as string) : null);
  const input = $derived({
    job_description: posting,
    company: detail.company ?? null,
    role: detail.title ?? null,
    work_country: country,
    use_cache: false, // a regeneration is always a new, charged draft
  });

  onMount(async () => {
    try {
      posting = await store.api.getPosting(store.profileId, store.jobId);
      estimate = await store.api.estimateRun(store.profileId, input);
    } catch (error) {
      estimateError = error instanceof Error ? error.message : 'The cost could not be estimated.';
    }
  });
  onDestroy(() => watch?.close());

  /** Follow the run; a dropped connection reattaches from the last event (lib/runwatch.ts). */
  function follow(id: string): void {
    settled = false;
    contact = 'live';
    watch = watchRun(store.api, store.profileId, id, {
      onEvent: (event) => void onEvent(event),
      onState: (state) => {
        contact = state;
        // Finished while we were away, with no terminal event left to replay: settle from the outcome.
        if (state === 'finished' && !settled) void settleFromStatus();
      },
    });
  }

  async function settleFromStatus(): Promise<void> {
    const status = runId ? await store.api.runStatus(store.profileId, runId).catch(() => null) : null;
    const outcome = status?.outcome;
    if (!outcome || settled) return;
    await onEvent({ type: outcome.ok ? 'done' : outcome.cancelled ? 'cancelled' : 'failed', seq: Number.MAX_SAFE_INTEGER, at: '' } as RunEvent);
  }

  async function ask(): Promise<void> {
    confirming = true;
    problem = null;
    await tick();
    group?.focus();
    store.say('This run is paid. Review the cost, then choose Start paid regeneration, or Cancel.');
  }

  async function back(): Promise<void> {
    confirming = false;
    await tick();
    document.getElementById('regen-open')?.focus();
  }

  async function start(): Promise<void> {
    phase = 'running';
    stage = 'Starting';
    problem = null;
    try {
      const started = await store.api.startRun(store.profileId, { ...input, balance_cv_pages: true, confirm_paid: true });
      runId = started.run_id;
      follow(started.run_id);
      confirming = false;
      await tick();
      heading?.focus();
      store.say('Regeneration started.');
    } catch (error) {
      phase = 'idle';
      confirming = true;
      problem = error instanceof ApiError && error.code === 'run_active'
        ? 'Another run is already active for this candidate. Wait for it to finish.'
        : error instanceof Error ? error.message : 'The run could not start. You were not charged.';
      await tick();
      group?.focus();
    }
  }

  async function onEvent(event: RunEvent): Promise<void> {
    const line = progressLine(event);
    if (line) stage = line;
    if ((event.type === 'done' || event.type === 'failed' || event.type === 'cancelled') && !settled) {
      settled = true;
      let status: RunStatus | null = null;
      try {
        status = runId ? await store.api.runStatus(store.profileId, runId) : null;
      } catch {
        status = null;
      }
      if (event.type === 'done') {
        phase = 'done';
        newJob = status?.outcome?.job_id ?? null;
        store.say('Regeneration finished. A new application was saved; this one is unchanged.');
      } else if (event.type === 'cancelled') {
        phase = 'cancelled';
        store.say('Regeneration cancelled. Calls already in progress are billed.');
      } else {
        phase = 'failed';
        problem = failureMessage(status);
        store.say(`Regeneration failed. ${problem}`);
      }
      await tick();
      heading?.focus();
    }
  }

  async function cancel(): Promise<void> {
    if (!runId) return;
    phase = 'cancelling';
    try {
      await store.api.cancelRun(store.profileId, runId);
      store.say('Cancel requested. The run stops before its next paid call.');
    } catch (error) {
      phase = 'running';
      problem = error instanceof Error ? error.message : 'The cancel request failed.';
    }
  }
</script>

<div class="regen" data-regen>
  {#if phase === 'idle' && !confirming}
    {#if estimateError}
      <p class="err" role="alert">Regeneration is unavailable: {estimateError} Nothing was changed.</p>
      <button class="btn" id="regen-open" disabled aria-describedby="regen-why">Regenerate (paid, cost unknown)</button>
      <span class="vh" id="regen-why">Disabled because the cost could not be estimated.</span>
    {:else}
      <button class="btn" id="regen-open" data-act="regen" disabled={!estimate} onclick={ask}>
        Regenerate (paid{about ? `, ${about}` : ''})
      </button>
      {#if !estimate}<span class="muted small" role="status">Estimating the cost</span>{/if}
      <p class="muted small">Regenerating lets the model use the current profile in a full new draft. It is saved as a new application; this one, your manual edits and your versions stay as they are.</p>
    {/if}
  {/if}

  {#if confirming && estimate}
    <div class="confirm" role="group" tabindex="-1" bind:this={group} data-group aria-labelledby="regen-lead" aria-describedby="regen-desc">
      <p id="regen-desc"><b id="regen-lead">This run is paid.</b> It sends your profile ({store.profileId}) and the saved posting to {whoGetsIt(estimate)}.
        A new draft is always charged; the cache is not used. Estimated {rangeLabel(estimate) ?? 'cost unavailable'}. {capLine(estimate)}</p>
      {#if problem}<p class="err" role="alert">{problem}</p>{/if}
      <div class="acts">
        <button class="btn primary" data-act="regen-go" onclick={start}>Start paid regeneration</button>
        <button class="btn quiet" data-act="regen-no" onclick={back}>Cancel</button>
      </div>
    </div>
  {/if}

  {#if phase !== 'idle'}
    <div class="regen-run" aria-live="polite">
      <h3 tabindex="-1" bind:this={heading} class="regen-h">
        {#if phase === 'running'}Regenerating{:else if phase === 'cancelling'}Cancelling{:else if phase === 'done'}Regeneration finished{:else if phase === 'cancelled'}Regeneration cancelled{:else}Regeneration did not finish{/if}
      </h3>
      {#if busy}<p class="muted small">{stage}. This can take a minute.</p>
        <RunContact state={contact} onCheck={() => void watch?.check()} />
        <button class="btn" data-act="regen-cancel" disabled={phase === 'cancelling'} onclick={cancel}>{phase === 'cancelling' ? 'Cancelling' : 'Cancel the run'}</button>
        <p class="muted small">Cancel stops before the next paid call. A call already in progress finishes and is billed.</p>
      {:else if phase === 'done'}
        <p>A new application was saved. This one is unchanged.</p>
        {#if newJob}<a class="btn primary" data-act="open-new" href={workspaceHref(newJob)}>Open the new application</a>{/if}
      {:else if phase === 'cancelled'}
        <p>Stopped before the next paid call. Drafts made so far are kept where there are any.</p>
        <button class="btn" onclick={() => { phase = 'idle'; }}>Back</button>
      {:else}
        <p class="err" role="alert">{problem ?? 'The run did not finish.'}</p>
        <button class="btn" onclick={() => { phase = 'idle'; problem = null; }}>Back</button>
      {/if}
    </div>
  {/if}
</div>
