<script lang="ts">
  import { tick } from 'svelte';
  import type { CatalogueView, JobSourcesView } from '../../api/generated';
  import { ApiError } from '../../api/http';
  import type { JobsApi } from '../../api/types';

  /**
   * The public starter catalogue (R3): browse employer boards by domain and market and copy
   * chosen ones into this candidate's own list in one save. The catalogue is shared and never
   * tied to a candidate; its entries, labels and check dates come from the server.
   */
  let {
    api,
    profileId,
    revision,
    onadded,
  }: { api: JobsApi; profileId: string; revision: string | null; onadded: (view: JobSourcesView, message: string) => void } = $props();

  let catalogue = $state<CatalogueView | null>(null);
  let loadError = $state<string | null>(null);
  let domain = $state('');
  let market = $state('');
  let text = $state('');
  let chosen = $state<Set<string>>(new Set());
  let adding = $state(false);
  let addError = $state<string | null>(null);
  let capacityWarning = $state<string | null>(null);
  let loading = $state(false);
  let heading: HTMLElement | undefined = $state();
  let request = 0;

  const addable = $derived(catalogue?.entries.filter((e) => !e.in_list) ?? []);
  const count = $derived(chosen.size);

  async function load(): Promise<void> {
    const mine = ++request;
    loading = true;
    try {
      const next = await api.getJobCatalogue(profileId, { domain: domain || null, market: market || null, q: text.trim() || null });
      if (mine !== request) return;
      catalogue = next;
      loadError = null;
      const visible = new Set(next.entries.filter((e) => !e.in_list).map((e) => e.id));
      chosen = new Set([...chosen].filter((id) => visible.has(id)));
    } catch (e) {
      if (mine === request) loadError = e instanceof Error ? e.message : 'The catalogue could not be loaded.';
    } finally {
      if (mine === request) loading = false;
    }
  }

  /** Open the catalogue on one domain and market (a coverage gap's call to action). */
  export async function show(nextDomain: string, nextMarket: string): Promise<void> {
    domain = nextDomain;
    market = nextMarket;
    text = '';
    await load();
    await tick();
    heading?.scrollIntoView({ block: 'start' });
    heading?.focus();
  }

  /** Reload which boards are already listed after the list changed elsewhere. */
  export function refresh(): void {
    if (catalogue) void load();
  }

  function toggle(id: string, on: boolean): void {
    const next = new Set(chosen);
    if (on) next.add(id); else next.delete(id);
    chosen = next;
  }

  function chooseAll(): void {
    chosen = new Set(addable.map((e) => e.id));
  }

  async function add(): Promise<void> {
    if (!count) return;
    adding = true;
    addError = null;
    try {
      const result = await api.addCatalogueBoards(profileId, [...chosen], revision);
      const n = result.added.length;
      chosen = new Set();
      capacityWarning = result.sources.capacity?.warning ?? null;
      // The editor's update refreshes this list's "Already added" marks.
      onadded(result.sources, `Added ${n} ${n === 1 ? 'board' : 'boards'} from the catalogue.`);
    } catch (e) {
      addError = e instanceof ApiError && e.status === 409
        ? 'The board list changed in another window. Reload the page and choose again.'
        : e instanceof Error ? e.message : 'The boards could not be added.';
    } finally {
      adding = false;
    }
  }
</script>

<div class="jobs-catalogue" role="group" aria-labelledby="jobs-catalogue-h">
  <h3 id="jobs-catalogue-h" bind:this={heading} tabindex="-1">Add from the starter catalogue</h3>
  <p class="muted small">Public employer boards, each checked live once, grouped by domain and by the markets their postings named. Adding copies a board into this candidate's own list.</p>
  {#if !catalogue && !loadError}
    <button type="button" class="btn" onclick={load} disabled={loading}>{loading ? 'Loading the catalogue' : 'Browse the catalogue'}</button>
  {:else if loadError}
    <div class="banner bad" role="alert"><span>The catalogue could not be loaded. {loadError}</span><button class="linkbtn" onclick={load}>Try again</button></div>
  {:else if catalogue}
    <form class="jobs-catalogue-filters" onsubmit={(e) => { e.preventDefault(); void load(); }}>
      <div class="f">
        <label for="jobs-cat-domain">Domain</label>
        <select id="jobs-cat-domain" bind:value={domain} onchange={load}>
          <option value="">All domains</option>
          {#each catalogue.domains as option (option.value)}<option value={option.value}>{option.label}</option>{/each}
        </select>
      </div>
      <div class="f">
        <label for="jobs-cat-market">Market</label>
        <select id="jobs-cat-market" bind:value={market} onchange={load}>
          <option value="">All markets</option>
          {#each catalogue.markets as option (option.value)}<option value={option.value}>{option.label}</option>{/each}
        </select>
      </div>
      <div class="f">
        <label for="jobs-cat-q">Employer</label>
        <input id="jobs-cat-q" type="search" bind:value={text} autocomplete="off" />
      </div>
      <div><button type="submit" class="btn">Filter</button></div>
    </form>
    <p class="small" role="status" aria-live="polite">
      {loading ? 'Updating' : `${catalogue.matching} of ${catalogue.total} boards match${addable.length !== catalogue.matching ? `; ${catalogue.matching - addable.length} already in the list` : ''}.`}
    </p>
    {#if addError}<p class="err" role="alert">{addError}</p>{/if}
    {#if capacityWarning}<div class="banner warn" role="note"><span>{capacityWarning}</span></div>{/if}
    {#if catalogue.entries.length}
      <div class="jobs-inline-actions">
        <button type="button" class="btn primary" disabled={!count || adding} onclick={add}>
          {adding ? 'Adding' : count ? `Add ${count} ${count === 1 ? 'board' : 'boards'}` : 'Choose boards to add'}
        </button>
        {#if addable.length > 1}<button type="button" class="btn quiet" onclick={chooseAll}>Choose all {addable.length}</button>{/if}
        {#if count}<button type="button" class="btn quiet" onclick={() => (chosen = new Set())}>Clear choice</button>{/if}
      </div>
      <ul class="jobs-catalogue-list" aria-label="Catalogue boards">
        {#each catalogue.entries as entry (entry.id)}
          <li class:listed={entry.in_list}>
            <label class="check">
              <input type="checkbox" disabled={entry.in_list} checked={entry.in_list || chosen.has(entry.id)}
                onchange={(e) => toggle(entry.id, e.currentTarget.checked)} />
              <span class="jobs-catalogue-text">
                <b>{entry.company}</b>
                <span class="muted small">{entry.family_name} · {entry.identifier} · {entry.postings} open {entry.postings === 1 ? 'posting' : 'postings'} on {entry.verified_on}</span>
                <span class="small">{entry.domains.map((d) => d.label).join(', ')} · {entry.markets.map((m) => m.label).join(', ')}</span>
                {#if entry.in_list}<span class="chip ok">Already added</span>{/if}
              </span>
            </label>
          </li>
        {/each}
      </ul>
    {:else}
      <p class="muted">No catalogue boards match. Choose another domain or market, or add an employer's board by name above.</p>
    {/if}
  {/if}
</div>
