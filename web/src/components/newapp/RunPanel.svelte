<script lang="ts">
  import { onMount } from 'svelte';
  import type { NewAppStore } from '../../lib/newapp.svelte';
  import { announce, clock, elapsedSeconds, isActive, money, visibleStages, type StageRow } from '../../lib/newapp';
  import { workspaceHref } from '../../lib/routes';

  let { store }: { store: NewAppStore } = $props();

  const run = $derived(store.run);
  const active = $derived(isActive(run.phase));
  const rows = $derived(visibleStages(run));
  const subject = $derived(store.company.trim() || store.role.trim() || 'this posting');
  let now = $state(Date.now());

  onMount(() => {
    const timer = setInterval(() => { now = Date.now(); }, 1000);
    return () => clearInterval(timer);
  });

  const title = $derived.by(() => {
    switch (run.phase) {
      case 'done': return run.letterError ? `CV ready for ${subject}, without a cover letter` : run.cacheHit ? `Stored draft ready for ${subject}` : `Draft ready for ${subject}`;
      case 'capped': return 'Stopped at the cost cap';
      case 'failed': return 'The draft could not be finished';
      case 'cancelled': return 'Run cancelled';
      case 'lost': return 'This run is no longer on the server';
      default: return `Drafting for ${subject}`;
    }
  });

  function stageSeconds(row: StageRow): number {
    return row.seconds + (row.state === 'run' && row.enteredMs !== null ? Math.max(0, (now - row.enteredMs) / 1000) : 0);
  }
  function rowNote(row: StageRow): string {
    if (row.state === 'wait') return 'waiting';
    if (row.state === 'skipped') return 'not needed';
    if (row.state === 'stopped') return 'stopped';
    const attempt = row.attempt && row.max && row.max > 1 ? `attempt ${row.attempt} of ${row.max}, ` : '';
    return `${attempt}${stageSeconds(row).toFixed(1)} s`;
  }
  const stateWord: Record<StageRow['state'], string> = { wait: 'Waiting', run: 'In progress', done: 'Done', skipped: 'Not needed', stopped: 'Stopped' };

  const spent = $derived(run.spendUsd !== null ? money(run.spendUsd) : '$0.00');
  const kept = $derived(
    run.draftsSaved
      ? 'The drafts made so far were kept as an unfinished application in the Library.'
      : 'Nothing was saved to the Library.',
  );
  const doneLine = $derived.by(() => {
    if (run.cacheHit) return 'A stored draft was reused. Nothing was billed.';
    const pages = (n: number) => `${n} ${n === 1 ? 'page' : 'pages'}`;
    const parts = [run.cvPages !== null ? `CV ${pages(run.cvPages)}` : '', run.letterPages !== null ? `letter ${pages(run.letterPages)}` : ''].filter(Boolean);
    return `${parts.length ? `${parts.join(', ')}. ` : ''}Spent ${spent}.`;
  });
  const capText = $derived(run.capUsd !== null ? ` of the ${money(run.capUsd)} cap` : '');
</script>

<div class="na-block na-runpanel" data-phase={run.phase}>
  <div class="na-runhead">
    <h2 id="np-title" tabindex="-1">{title}</h2>
    <span class="num" data-testid="np-total">{clock(elapsedSeconds(run, now))} elapsed, {spent} spent</span>
  </div>

  {#if run.connection !== 'live' && active}
    <div class="banner warn" role="alert">
      <span>
        {run.connection === 'offline' ? 'You are offline or the CV Tailor server stopped answering.' : 'Lost the connection to the CV Tailor server.'}
        The draft keeps running if the server is still up. This page reconnects by itself.
      </span>
      <button class="linkbtn" onclick={() => void store.reconnect()}>Check now</button>
    </div>
  {/if}

  <ol class="na-stages" aria-label="Stages">
    {#each rows as row (row.id)}
      <li data-s={row.state} data-stage={row.id} aria-current={row.state === 'run' ? 'step' : undefined}>
        <span class="na-sq" aria-hidden="true"></span>
        <span><span class="vh">{stateWord[row.state]}: </span>{row.label}</span>
        <span class="num n">{rowNote(row)}</span>
      </li>
    {/each}
  </ol>
  <p class="vh" role="status" aria-live="polite" id="np-live">{announce(run)}</p>

  {#if run.phase === 'done'}
    <div class="na-end ok">
      <p>{doneLine} Review it before you send anything.</p>
      {#if run.letterError}
        <p data-letter-error><b>The cover letter could not be drafted</b>, so the valid CV was kept and saved without one. Draft the letter from the workspace's Letter tab (paid). Why: {run.letterError}</p>
      {/if}
      <div class="acts">
        {#if run.jobId}<a class="btn primary" href={workspaceHref(run.jobId)}>Open workspace</a>{:else}<a class="btn primary" href="#library">Open library</a>{/if}
        <button class="btn quiet" onclick={() => store.startAnother()}>Start another</button>
      </div>
    </div>
  {:else if run.phase === 'capped'}
    <div class="banner warn na-endbanner" role="alert">
      <span>
        <b>The run reached the cost cap.</b> It spent {spent}{capText} and made no further provider calls. {kept}
        Raise the cap in Settings, or use a shorter posting, then try again.
      </span>
    </div>
    <div class="acts">
      {#if run.jobId && run.draftsSaved}<a class="btn" href={workspaceHref(run.jobId)}>Open the drafts</a>{/if}
      <button class="btn primary" onclick={() => store.backToPosting()}>Back to the posting</button>
    </div>
  {:else if run.phase === 'failed'}
    <div class="banner bad na-endbanner" role="alert">
      <span>
        <b>The run stopped.</b> {run.error || 'The provider or a check failed.'} It spent {spent}. {kept}
      </span>
    </div>
    <div class="acts">
      {#if run.jobId && run.draftsSaved}<a class="btn" href={workspaceHref(run.jobId)}>Open the drafts</a>{/if}
      <button class="btn primary" onclick={() => store.backToPosting()}>Back to the posting</button>
    </div>
  {:else if run.phase === 'cancelled'}
    <div class="banner na-endbanner" role="status">
      <span><b>You cancelled the run.</b> It spent {spent}. {kept}</span>
    </div>
    <div class="acts">
      {#if run.jobId && run.draftsSaved}<a class="btn" href={workspaceHref(run.jobId)}>Open the drafts</a>{/if}
      <button class="btn primary" onclick={() => store.backToPosting()}>Back to the posting</button>
    </div>
  {:else if run.phase === 'lost'}
    <div class="banner warn na-endbanner" role="alert">
      <span>The server was restarted, so this run's progress is gone. If it finished before that, it is in the Library; the money it spent is not shown here.</span>
    </div>
    <div class="acts">
      <a class="btn" href="#library">Open library</a>
      <button class="btn primary" onclick={() => store.backToPosting()}>Back to the posting</button>
    </div>
  {:else}
    <div class="na-runfoot">
      <span class="muted">You can leave this page. The run continues, and this screen shows it again when you come back.</span>
      <button class="btn" data-act="cancel" disabled={run.cancelRequested || run.phase === 'starting'} onclick={() => void store.cancel()}>
        {run.cancelRequested ? 'Stopping' : 'Cancel run'}
      </button>
    </div>
    {#if run.cancelRequested}
      <p class="na-line" role="status">Stopping before the next provider call. A call already in progress finishes and is billed.</p>
    {/if}
    {#if store.cancelError}<div class="banner warn" role="alert"><span>{store.cancelError}</span></div>{/if}
  {/if}
</div>
