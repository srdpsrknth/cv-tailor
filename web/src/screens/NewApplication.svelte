<script lang="ts">
  import { getContext, onDestroy, onMount, tick, untrack } from 'svelte';
  import type { ApiClient } from '../api/types';
  import BeforeRun from '../components/newapp/BeforeRun.svelte';
  import PortalQuestions from '../components/newapp/PortalQuestions.svelte';
  import PostingLink from '../components/newapp/PostingLink.svelte';
  import PostingPaste from '../components/newapp/PostingPaste.svelte';
  import PostingSource from '../components/newapp/PostingSource.svelte';
  import ReadFields from '../components/newapp/ReadFields.svelte';
  import RunOptions from '../components/newapp/RunOptions.svelte';
  import RunPanel from '../components/newapp/RunPanel.svelte';
  import type { CandidateStore } from '../lib/candidate.svelte';
  import { NewAppStore } from '../lib/newapp.svelte';

  /**
   * New application (WP6): paste a posting, check what was read from it, see the estimate,
   * confirm the paid run, follow it. Nothing is sent until the confirm group's own button.
   */
  let { api, profileId }: { api: ApiClient; profileId: string } = $props();

  const candidates = getContext<CandidateStore>('candidates');
  // The screen is keyed on the candidate epoch, so the store lives exactly as long as one candidate.
  // svelte-ignore state_referenced_locally
  const store = new NewAppStore(api, profileId, candidates.epoch);

  const idle = $derived(store.run.phase === 'idle');
  let ready = false;
  let lastPhase = store.run.phase;

  onMount(() => {
    const forget = candidates.registerDirtyCheck(() => store.dirty);
    void store.init().finally(() => { ready = true; lastPhase = store.run.phase; });
    return forget;
  });
  onDestroy(() => store.dispose());

  // Starting, cancelling and finishing move focus to the progress heading, which also reads
  // out the new state. A run found again after a reload is not announced by stealing focus.
  $effect(() => {
    const phase = store.run.phase;
    untrack(() => {
      const moved = ready && phase !== lastPhase && phase !== 'idle';
      lastPhase = phase;
      if (moved) void tick().then(() => document.getElementById('np-title')?.focus());
    });
  });

  const subject = $derived(store.company.trim() || 'the posting');
</script>

<section class="view na" aria-labelledby="screen-title">
  <div class="wshead">
    <div>
      <h1 id="screen-title" tabindex="-1">New application</h1>
      <p class="sub">Paste a posting, check what was read from it, then start a draft of the CV and cover letter. Nothing is sent until you confirm.</p>
    </div>
  </div>

  {#if store.loadError}
    <div class="banner warn" role="alert">
      <span>Some options did not load. {store.loadError}</span>
      <button class="linkbtn" onclick={() => void store.init()}>Try again</button>
    </div>
  {/if}

  {#if idle && store.pendingHandoff}
    <div class="banner" role="status">
      <span>You chose the {store.pendingHandoff.role || 'posting'}{store.pendingHandoff.company ? ` at ${store.pendingHandoff.company}` : ''} in Jobs. This form already holds other posting text.</span>
      <span class="banner-actions">
        <button class="linkbtn" onclick={() => store.useHandoff()}>Replace with the posting from Jobs</button>
        <button class="linkbtn" onclick={() => store.dismissHandoff()}>Keep my text</button>
      </span>
    </div>
  {/if}

  {#if idle && store.fullStatus === 'reading'}
    <div class="banner" role="status">
      <span>Reading the full posting from {store.fullSource || 'its page'}. The job board’s short text is in the form until then.</span>
    </div>
  {:else if idle && store.fullStatus === 'read'}
    <div class="banner" role="status">
      <span>The full posting was read from its page and is in the form.</span>
      <button class="linkbtn" onclick={() => store.dismissFullStatus()}>Dismiss</button>
    </div>
  {:else if idle && store.fullStatus === 'failed'}
    <div class="banner warn" role="alert">
      <span>The full posting could not be read. {store.fullError} {store.text.trim() ? 'The job board’s short text is in the form.' : 'The job board published no text for it.'}</span>
      <span class="banner-actions">
        <button class="linkbtn" onclick={() => store.retryFullPosting()}>Try again</button>
        <button class="linkbtn" onclick={() => store.dismissFullStatus()}>Dismiss</button>
      </span>
    </div>
  {:else if idle && store.fullStatus === 'interrupted'}
    <div class="banner" role="status">
      <span>Reading the full posting from {store.fullSource || 'its page'} stopped when you left this screen.</span>
      <span class="banner-actions">
        <button class="linkbtn" onclick={() => store.retryFullPosting()}>Read the full posting</button>
        <button class="linkbtn" onclick={() => store.dismissFullStatus()}>Dismiss</button>
      </span>
    </div>
  {/if}

  {#if idle}
    <div class="na-grid">
      <div class="ng-post na-post-stack"><PostingLink {store} /><PostingPaste {store} /><PortalQuestions {store} /></div>
      <div class="ng-fields"><ReadFields {store} /><PostingSource {store} /><RunOptions {store} /></div>
      <div class="ng-run"><BeforeRun {store} /></div>
    </div>
  {:else}
    <div class="na-runlayout">
      <RunPanel {store} />
      <aside class="na-block na-ref" aria-labelledby="np-ref-title">
        <h2 id="np-ref-title">What was sent for {subject}</h2>
        <dl class="na-facts">
          <div><dt>Company</dt><dd>{store.company || 'Not given'}</dd></div>
          <div><dt>Role</dt><dd>{store.role || 'Not given'}</dd></div>
          <div><dt>Country</dt><dd>{store.country || 'Not given'}</dd></div>
          <div><dt>CV layout</dt><dd>{store.options?.layouts.find((l) => l.id === store.layoutId)?.label ?? store.layoutId}</dd></div>
          <div><dt>Posting URL</dt><dd class="na-provenance">{store.url.trim() || 'Not given'}</dd></div>
          <div><dt>Posted on</dt><dd>{store.postedOn || 'Not given'}</dd></div>
          <div><dt>Portal questions</dt><dd>{store.sentQuestions ? `${store.sentQuestions} saved with the application` : 'None'}</dd></div>
        </dl>
        <!-- A scrollable region must be reachable by keyboard. -->
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <pre class="na-posting" role="region" tabindex="0" aria-label="Posting text">{store.text}</pre>
      </aside>
    </div>
  {/if}
</section>
