<script lang="ts">
  import { onDestroy, tick } from 'svelte';
  import type { Estimate, RunEvent, RunStatus } from '../../api/generated';
  import { ApiError } from '../../api/http';
  import { watchRun, type RunWatch, type WatchState } from '../../lib/runwatch';
  import RunContact from './RunContact.svelte';
  import { aboutCost, capLine, failureMessage, progressLine, rangeLabel, whoGetsIt, type RunPhase } from '../../lib/regenerate';
  import { workspaceHref } from '../../lib/routes';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';

  /**
   * The CV and Cover letter tabs of a legacy "answers only" application (WP12). Every application
   * has a CV now, so these tabs offer one: "Draft CV and cover letter (paid, about $X)", behind the
   * usual confirm group; only "Start paid draft" sends `confirm_paid`. The documents are saved as a
   * new application that starts with a copy of these answers and the posting's provenance. This
   * application, and its answer history, stay exactly as they are.
   */
  let { store, which = 'cv', shown = true }: { store: WorkspaceStore; which?: 'cv' | 'letter'; shown?: boolean } = $props();

  const detail = $derived(store.detail!);
  const drafted = $derived(detail.links?.cv_drafted_in ?? []);
  let estimate = $state<Estimate | null>(null);
  let estimateError = $state<string | null>(null);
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
  const id = (part: string) => `draftcv-${which}-${part}`;

  // The estimate is asked for once, when the tab is first shown, not on every visit.
  let asked = false;
  $effect(() => {
    if (!shown || asked || drafted.length) return;
    asked = true;
    store.api.draftCvEstimate(store.profileId, store.jobId).then(
      (value) => { estimate = value; },
      (error) => { estimateError = error instanceof Error ? error.message : 'The cost could not be estimated.'; },
    );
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
    store.say('This draft is paid. Review the cost, then choose Start paid draft, or Cancel.');
  }

  async function back(): Promise<void> {
    confirming = false;
    await tick();
    document.getElementById(id('open'))?.focus();
  }

  async function start(): Promise<void> {
    phase = 'running';
    stage = 'Starting';
    problem = null;
    try {
      const started = await store.api.draftCv(store.profileId, store.jobId, { confirm_paid: true });
      runId = started.run_id;
      follow(started.run_id);
      confirming = false;
      await tick();
      heading?.focus();
      store.say('Drafting the CV and cover letter started.');
    } catch (error) {
      phase = 'idle';
      confirming = true;
      problem = error instanceof ApiError && error.code === 'run_active'
        ? 'Another run is already active for this candidate. Wait for it to finish.'
        : error instanceof Error ? error.message : 'The draft could not start. You were not charged.';
      await tick();
      group?.focus();
    }
  }

  async function onEvent(event: RunEvent): Promise<void> {
    const line = progressLine(event);
    if (line) stage = line;
    if (event.type !== 'done' && event.type !== 'failed' && event.type !== 'cancelled') return;
    if (settled) return;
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
      store.say('The CV and cover letter are ready in a new application, with a copy of these answers.');
    } else if (event.type === 'cancelled') {
      phase = 'cancelled';
      store.say('Draft cancelled. Calls already in progress are billed.');
    } else {
      phase = 'failed';
      problem = failureMessage(status);
      store.say(`The draft did not finish. ${problem}`);
    }
    await tick();
    heading?.focus();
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

<div class="draftcv empty-state" data-draftcv={which}>
  <h2 id={id('title')}>No {which === 'cv' ? 'CV' : 'cover letter'} for this application yet</h2>
  {#if drafted.length}
    <p>A CV and cover letter for this posting were drafted in a linked application. Its portal answers started as a copy of these; the answers here are kept as they were.</p>
    <p><a class="btn primary" href={workspaceHref(drafted[drafted.length - 1].job_id)} data-act="open-linked">Open the application with the CV</a></p>
  {:else if phase === 'idle' && !confirming}
    <p>This application was saved for portal answers only. Every application can have a CV now: drafting one uses the saved posting and your current profile.</p>
    <p class="muted small">The CV and cover letter are saved as a new application that starts with a copy of these answers, as saved when you start, and of this posting's source details. This application and its answers are not changed.</p>
    {#if estimateError}
      <p class="err" role="alert">Drafting is unavailable: {estimateError} Nothing was changed.</p>
      <button class="btn" id={id('open')} disabled aria-describedby={id('why')}>Draft CV and cover letter (paid, cost unknown)</button>
      <span class="vh" id={id('why')}>Disabled because the cost could not be estimated.</span>
    {:else}
      <button class="btn primary" id={id('open')} data-act="draft-cv" disabled={!estimate} onclick={ask}>
        Draft CV and cover letter (paid{about ? `, ${about}` : ''})
      </button>
      {#if !estimate}<span class="muted small" role="status">Estimating the cost</span>{/if}
    {/if}
  {/if}

  {#if confirming && estimate}
    <div class="confirm" role="group" tabindex="-1" bind:this={group} data-group aria-labelledby={id('lead')} aria-describedby={id('desc')}>
      <p id={id('desc')}><b id={id('lead')}>This draft is paid.</b> It sends your profile ({store.profileId}) and the saved posting to {whoGetsIt(estimate)}.
        Estimated {rangeLabel(estimate) ?? 'cost unavailable'}. {capLine(estimate)}</p>
      {#if problem}<p class="err" role="alert">{problem}</p>{/if}
      <div class="acts">
        <button class="btn primary" data-act="draft-cv-go" onclick={start}>Start paid draft</button>
        <button class="btn quiet" data-act="draft-cv-no" onclick={back}>Cancel</button>
      </div>
    </div>
  {/if}

  {#if phase !== 'idle'}
    <div class="regen-run" aria-live="polite">
      <h3 tabindex="-1" bind:this={heading} class="regen-h">
        {#if phase === 'running'}Drafting the CV and cover letter{:else if phase === 'cancelling'}Cancelling{:else if phase === 'done'}CV and cover letter ready{:else if phase === 'cancelled'}Draft cancelled{:else}The draft did not finish{/if}
      </h3>
      {#if busy}
        <p class="muted small">{stage}. This can take a minute.</p>
        <RunContact state={contact} onCheck={() => void watch?.check()} />
        <button class="btn" data-act="draft-cv-cancel" disabled={phase === 'cancelling'} onclick={cancel}>{phase === 'cancelling' ? 'Cancelling' : 'Cancel the run'}</button>
        <p class="muted small">Cancel stops before the next paid call. A call already in progress finishes and is billed.</p>
      {:else if phase === 'done'}
        <p>They were saved as a new application with a copy of these answers. This application is unchanged.</p>
        {#if newJob}<a class="btn primary" data-act="open-new" href={workspaceHref(newJob)}>Open the new application</a>{/if}
      {:else if phase === 'cancelled'}
        <p>Stopped before the next paid call. Anything already drafted is kept in a new application.</p>
        <button class="btn" onclick={() => { phase = 'idle'; }}>Back</button>
      {:else}
        <p class="err" role="alert">{problem ?? 'The run did not finish.'}</p>
        <button class="btn" onclick={() => { phase = 'idle'; problem = null; }}>Back</button>
      {/if}
    </div>
  {/if}
</div>
