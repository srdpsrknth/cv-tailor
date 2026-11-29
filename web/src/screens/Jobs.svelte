<script lang="ts">
  import { onMount, tick } from 'svelte';
  import type { JobResult, JobsSearchResponse, SourcesResponse } from '../api/generated';
  import { ApiError } from '../api/http';
  import type { JobsApi } from '../api/types';
  import PreviewPane from '../components/jobs/PreviewPane.svelte';
  import ResultCard from '../components/jobs/ResultCard.svelte';
  import SearchForm from '../components/jobs/SearchForm.svelte';
  import SourcesSection from '../components/jobs/SourcesSection.svelte';
  import { setHandoff, stampHandoff } from '../lib/handoff';
  import { failureText, searchSummary, toRequest, type FormValues } from '../lib/jobs';
  import '../styles/jobs.css';

  /** The Jobs screen (WP11): today's free search, honest about sample boards. The full redesign is ADR 0030. */
  let { api, profileId, candidateName }: { api: JobsApi; profileId: string; candidateName: string } = $props();

  let values = $state<FormValues>({ keywords: '', country: '', city: '', remote: false, limit: '50', includeIneligible: false });
  let defaultsError = $state<string | null>(null);
  let searching = $state(false);
  let response = $state<JobsSearchResponse | null>(null);
  let searchError = $state<string | null>(null);
  let countryError = $state<string | null>(null);
  let selectedKey = $state<string | null>(null);
  let sources = $state<SourcesResponse | null>(null);
  let sourcesError = $state<string | null>(null);
  let wide = $state(false);
  let resultsHeading: HTMLElement | undefined = $state();

  const selected = $derived(response?.results.find((r) => r.key === selectedKey) ?? response?.results[0] ?? null);

  onMount(() => {
    const query = matchMedia('(min-width: 1600px)');
    const sync = () => { wide = query.matches; };
    sync();
    query.addEventListener('change', sync);

    let alive = true;
    api.getJobDefaults(profileId).then(
      (d) => {
        if (!alive) return;
        // Saved preferences only fill what the user has not already typed.
        values = {
          ...values,
          keywords: values.keywords || (d.keywords ?? ''),
          country: values.country || (d.country ?? ''),
          city: values.city || (d.city ?? ''),
          remote: values.remote || (d.remote ?? false),
          limit: values.limit === '50' ? String(d.limit) : values.limit,
        };
      },
      (e) => { if (alive) defaultsError = e instanceof Error ? e.message : 'Your saved search preferences could not be loaded.'; },
    );
    api.getJobSources().then(
      (s) => { if (alive) sources = s; },
      (e) => { if (alive) sourcesError = e instanceof Error ? e.message : 'Unknown error.'; },
    );
    return () => { alive = false; query.removeEventListener('change', sync); };
  });

  async function search(): Promise<void> {
    searching = true;
    searchError = null;
    countryError = null;
    try {
      const next = await api.searchJobs(profileId, toRequest(values));
      response = next;
      selectedKey = next.results[0]?.key ?? null;
      searching = false;
      await tick();
      resultsHeading?.focus();
    } catch (e) {
      response = null;
      if (e instanceof ApiError && e.status === 400 && /country/i.test(e.message)) {
        countryError = e.message;
        document.getElementById('jobs-country')?.focus();
      } else {
        searchError = e instanceof Error ? e.message : 'The search failed.';
      }
    } finally {
      searching = false;
    }
  }

  function use(result: JobResult): void {
    setHandoff(stampHandoff(result.handoff, profileId));
    location.hash = 'new';
  }
</script>

<section class="view jobs" aria-labelledby="screen-title">
  <div class="wshead">
    <div>
      <h1 id="screen-title" tabindex="-1">Jobs</h1>
      <p class="sub">Search public job boards for {candidateName}, then send a posting to a new application. Nothing is sent to an AI model here.</p>
    </div>
  </div>

  {#if defaultsError}
    <div class="banner warn" role="status"><span>Your saved search preferences could not be loaded, so the form starts empty. {defaultsError}</span></div>
  {/if}

  <SearchForm bind:values {searching} {countryError} onsearch={search} />

  <div class="jobs-live vh" role="status" aria-live="polite">
    {#if searching}Searching public job boards{:else if response}{response.results.length} postings shown{/if}
  </div>

  {#if searching}
    <p class="jobs-wait muted">Searching public job boards. This can take up to a minute; the form stays as you left it.</p>
  {:else if searchError}
    <div class="banner bad" role="alert"><span>The search failed. {searchError}</span><button class="linkbtn" onclick={search}>Try again</button></div>
  {:else if response}
    <div class="jobs-results">
      <div class="jobs-list-col">
        <h2 bind:this={resultsHeading} tabindex="-1" class="jobs-results-h">Results</h2>
        {#if response.any_sample && response.sample_notice}
          <div class="banner warn jobs-sample" role="note" data-testid="sample-banner">
            <span><b>Sample boards.</b> {response.sample_notice}</span>
          </div>
        {/if}
        <p class="muted jobs-summary">{searchSummary(response)}</p>

        {#if response.failures.length}
          <div class="banner warn jobs-failures" role="alert" data-testid="source-failures">
            <div>
              <b>{response.failures.length === 1 ? 'One source failed.' : `${response.failures.length} sources failed.`}</b> Results below come from the other sources only.
              <ul>
                {#each response.failures as failure (failure.source)}
                  <li>{failureText(failure)}</li>
                {/each}
              </ul>
            </div>
          </div>
        {/if}
        {#if response.notes.length}
          <details class="jobs-notes">
            <summary>{response.notes.length} {response.notes.length === 1 ? 'note' : 'notes'} about filtering</summary>
            <ul>{#each response.notes as note}<li>{note}</li>{/each}</ul>
          </details>
        {/if}

        {#if response.results.length === 0}
          <div class="stub jobs-empty">
            <p><b>No postings to show.</b></p>
            <p class="muted">
              {response.jobs_read === 0
                ? 'The sources returned nothing for this search.'
                : `${response.jobs_read} were read, but none are left after matching your eligibility and keywords.`}
              Try fewer keywords, or leave the country empty.
            </p>
          </div>
        {:else}
          <ol class="jobs-list" aria-label="Search results">
            {#each response.results as result, i (result.key)}
              <li>
                <ResultCard {result} index={i} {wide} selected={selected?.key === result.key} onselect={() => (selectedKey = result.key)} onuse={() => use(result)} />
              </li>
            {/each}
          </ol>
        {/if}
      </div>
      {#if wide && response.results.length}
        <PreviewPane result={selected} />
      {/if}
    </div>
  {:else}
    <p class="muted jobs-wait">Set your keywords and country, then search. Results appear here.</p>
  {/if}

  <SourcesSection {sources} error={sourcesError} />
</section>
