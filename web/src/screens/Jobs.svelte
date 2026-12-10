<script lang="ts">
  import { onMount, tick } from 'svelte';
  import type { JobResultView, JobSearchDefaults, JobSearchPage, JobSearchStart, JobSourcesView, SavedSearchView, SearchEvent, SearchRunStatus } from '../api/generated';
  import { ApiError } from '../api/http';
  import type { JobsApi } from '../api/types';
  import PreviewPane from '../components/jobs/PreviewPane.svelte';
  import ResultCard from '../components/jobs/ResultCard.svelte';
  import SavedSearches from '../components/jobs/SavedSearches.svelte';
  import SearchForm from '../components/jobs/SearchForm.svelte';
  import SearchProgress from '../components/jobs/SearchProgress.svelte';
  import SearchReport from '../components/jobs/SearchReport.svelte';
  import SourcesEditor from '../components/jobs/SourcesEditor.svelte';
  import { setHandoff, stampHandoff } from '../lib/handoff';
  import { applyEvent, emptyProgress, formFrom, pageLabel, toStart, type FormValues, type Progress } from '../lib/jobs';
  import { watchRun, type RunWatch, type WatchState } from '../lib/runwatch';
  import '../styles/jobs.css';

  /**
   * The Jobs screen (WP7a): a search of the candidate's own boards on the shared engine, as a run
   * with progress and cancel (R7), global paging, the funnel and board status, saved searches and the
   * board editor (R1). Every rule and label comes from the server.
   */
  let { api, profileId, candidateName }: { api: JobsApi; profileId: string; candidateName: string } = $props();

  const RUN_KEY = $derived(`cvtailor.jobs-run.${profileId}`);

  let defaults = $state<JobSearchDefaults | null>(null);
  let defaultsError = $state<string | null>(null);
  let values = $state<FormValues | null>(null);
  let fieldErrors = $state<{ query?: string | null; country?: string | null }>({});
  let sources = $state<JobSourcesView | null>(null);

  let runId = $state<string | null>(null);
  let progress = $state<Progress>(emptyProgress());
  let connection = $state<WatchState>('live');
  let cancelling = $state(false);
  let searchError = $state<string | null>(null);
  let page = $state<JobSearchPage | null>(null);
  let cursors = $state<(string | null)[]>([null]);
  let paging = $state(false);
  let selectedKey = $state<string | null>(null);
  let wide = $state(false);
  let announce = $state('');
  let resultsHeading: HTMLElement | undefined = $state();
  let editor: SourcesEditor | undefined = $state();
  let watch: RunWatch | null = null;

  const running = $derived(runId !== null && progress.finished === null && !searchError);
  const selected = $derived(page?.results.find((r) => r.key === selectedKey) ?? page?.results[0] ?? null);
  const noBoards = $derived(sources !== null && sources.sources.length === 0);
  const allOff = $derived(sources !== null && sources.sources.length > 0 && sources.enabled_count === 0);

  function remember(id: string | null): void {
    try {
      if (id) sessionStorage.setItem(RUN_KEY, id);
      else sessionStorage.removeItem(RUN_KEY);
    } catch {
      // Storage unavailable: a reload simply starts a new search.
    }
  }

  function recalled(): string | null {
    try {
      return sessionStorage.getItem(RUN_KEY);
    } catch {
      return null;
    }
  }

  onMount(() => {
    const query = matchMedia('(min-width: 1600px)');
    const sync = () => { wide = query.matches; };
    sync();
    query.addEventListener('change', sync);

    let alive = true;
    api.getJobDefaults(profileId).then(
      (d) => {
        if (!alive) return;
        defaults = d;
        values = formFrom(d.values);
      },
      (e) => { if (alive) defaultsError = e instanceof Error ? e.message : 'The search settings could not be loaded.'; },
    );
    // A reloaded page reattaches to the search it started (R7).
    const previous = recalled();
    if (previous) void reattach(previous);
    return () => { alive = false; query.removeEventListener('change', sync); watch?.close(); };
  });

  async function reattach(id: string): Promise<void> {
    try {
      const status = await api.jobSearchStatus(profileId, id);
      runId = id;
      progress = emptyProgress();
      follow(id);
      if (status.state === 'finished') announce = 'Showing your last search.';
    } catch {
      remember(null);
    }
  }

  function follow(id: string): void {
    watch?.close();
    connection = 'live';
    watch = watchRun<SearchEvent, SearchRunStatus>(
      { subscribeRun: api.subscribeJobSearch.bind(api), runStatus: api.jobSearchStatus.bind(api) },
      profileId,
      id,
      {
        onEvent: (event) => {
          progress = applyEvent(progress, event);
          if (event.type === 'done' || event.type === 'cancelled') void loadPage(id, null, true);
          if (event.type === 'failed') { searchError = progress.error; remember(null); }
        },
        onState: (state) => {
          connection = state;
          if (state === 'lost') { searchError = 'The server restarted and forgot this search. Search again.'; remember(null); runId = null; }
        },
      },
    );
  }

  async function start(body: JobSearchStart): Promise<void> {
    searchError = null;
    fieldErrors = {};
    page = null;
    cancelling = false;
    progress = emptyProgress();
    try {
      const started = await api.startJobSearch(profileId, body);
      runId = started.run_id;
      cursors = [null];
      if (body.saved_search_id) values = formFrom(started.values);
      remember(started.run_id);
      announce = 'Search started.';
      follow(started.run_id);
    } catch (e) {
      runId = null;
      if (e instanceof ApiError && e.code === 'invalid_query') {
        fieldErrors = { query: e.message };
        await tick();
        document.getElementById('jobs-query')?.focus();
      } else if (e instanceof ApiError && e.status === 400 && /country/i.test(e.message)) {
        fieldErrors = { country: e.message };
        await tick();
        document.getElementById('jobs-country')?.focus();
      } else {
        searchError = e instanceof Error ? e.message : 'The search could not start.';
      }
    }
  }

  function search(): void {
    if (values) void start(toStart(values));
  }

  function runSaved(saved: SavedSearchView): void {
    void start({ saved_search_id: saved.id });
  }

  async function cancel(): Promise<void> {
    if (!runId) return;
    cancelling = true;
    try {
      await api.cancelJobSearch(profileId, runId);
    } catch (e) {
      cancelling = false;
      searchError = e instanceof Error ? e.message : 'The search could not be cancelled.';
    }
  }

  async function loadPage(id: string, cursor: string | null, first = false): Promise<void> {
    paging = true;
    try {
      const next = await api.jobSearchResults(profileId, id, cursor);
      page = next;
      selectedKey = next.results[0]?.key ?? null;
      announce = `${pageLabel(next.page)}.`;
      await tick();
      resultsHeading?.focus();
      if (first) cursors = [null];
    } catch (e) {
      searchError = e instanceof Error ? e.message : 'The results could not be loaded.';
    } finally {
      paging = false;
    }
  }

  async function nextPage(): Promise<void> {
    if (!runId || !page?.next_cursor) return;
    const cursor = page.next_cursor;
    await loadPage(runId, cursor);
    cursors = [...cursors, cursor];
  }

  async function previousPage(): Promise<void> {
    if (!runId || cursors.length < 2) return;
    const back = cursors.slice(0, -1);
    await loadPage(runId, back[back.length - 1]);
    cursors = back;
  }

  function use(result: JobResultView): void {
    setHandoff(stampHandoff(result.handoff, profileId));
    location.hash = 'new';
  }
</script>

<section class="view jobs" aria-labelledby="screen-title">
  <div class="wshead">
    <div>
      <h1 id="screen-title" tabindex="-1">Jobs</h1>
      <p class="sub">Search {candidateName}'s job boards, then send a posting to a new application. Nothing is sent to an AI model here.</p>
    </div>
  </div>
  <p class="vh" role="status" aria-live="polite">{announce}</p>

  {#if defaultsError}
    <div class="banner bad" role="alert"><span>The search settings could not be loaded. {defaultsError}</span><button class="linkbtn" onclick={() => location.reload()}>Reload the page</button></div>
  {/if}

  {#if noBoards}
    <div class="jobs-empty-state" data-testid="no-boards">
      <h2>No job boards for {candidateName} yet</h2>
      <p class="muted">A search reads only this candidate's own boards. Add the employers' boards you want to follow, or paste a board list you already have.</p>
      <div class="jobs-inline-actions">
        <button type="button" class="btn primary" onclick={() => editor?.focusAdd()}>Add a board</button>
        <button type="button" class="btn" onclick={() => editor?.focusImport()}>Paste a board list</button>
      </div>
    </div>
  {:else if allOff}
    <div class="banner warn" role="note"><span>Every board is switched off, so a search reads nothing. Switch boards on under “Job boards”.</span></div>
  {/if}

  {#if values && defaults}
    <div class="jobs-top">
      <SearchForm bind:values seniorityOptions={defaults.vocabulary.seniority} pageSizeMax={defaults.page_size_max} busy={running} {fieldErrors} onsearch={search} />
      <SavedSearches {api} {profileId} current={values} busy={running} onrun={runSaved} />
    </div>
  {:else if !defaultsError}
    <p class="muted" role="status">Loading the search settings</p>
  {/if}

  {#if running}
    <SearchProgress {progress} {cancelling} {connection} oncancel={cancel} oncheck={() => watch?.check()} />
  {:else if searchError}
    <div class="banner bad" role="alert"><span>The search stopped. {searchError}</span><button class="linkbtn" onclick={search}>Search again</button></div>
  {:else if page}
    <div class="jobs-results">
      <div class="jobs-list-col">
        <div class="jobs-results-head">
          <h2 bind:this={resultsHeading} tabindex="-1" class="jobs-results-h">Results</h2>
          <p class="muted jobs-summary">{pageLabel(page.page)}{page.query ? ` for ${page.query}` : ''}</p>
        </div>
        <SearchReport {page} />

        {#if page.results.length === 0}
          <div class="stub jobs-empty">
            <p><b>No postings to show.</b></p>
            <p class="muted">
              {page.funnel.normalized === 0
                ? 'The boards returned no postings.'
                : `${page.funnel.normalized} postings were read, but the query and filters left none. The funnel above says what removed them.`}
            </p>
          </div>
        {:else}
          <ol class="jobs-list" aria-label="Search results" start={page.page.first}>
            {#each page.results as result (result.key)}
              <li>
                <ResultCard {result} {wide} selected={selected?.key === result.key} onselect={() => (selectedKey = result.key)} onuse={() => use(result)} />
              </li>
            {/each}
          </ol>
          <nav class="jobs-pager" aria-label="Result pages">
            <button type="button" class="btn" disabled={paging || cursors.length < 2} onclick={previousPage}>Previous page</button>
            <span class="muted small">{pageLabel(page.page)}</span>
            <button type="button" class="btn" disabled={paging || !page.next_cursor} onclick={nextPage}>Next page</button>
          </nav>
        {/if}
      </div>
      {#if wide && page.results.length}
        <PreviewPane result={selected} />
      {/if}
    </div>
  {:else if values && !noBoards}
    <p class="muted jobs-wait">Set the query and filters, then search. Results appear here.</p>
  {/if}

  <SourcesEditor bind:this={editor} {api} {profileId} {candidateName} onchange={(v) => (sources = v)} />
</section>
