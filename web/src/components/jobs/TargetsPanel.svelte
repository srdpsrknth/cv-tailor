<script lang="ts">
  import { onMount, tick } from 'svelte';
  import type { CoverageView, JobTargetsView } from '../../api/generated';
  import { ApiError } from '../../api/http';
  import type { JobsApi } from '../../api/types';

  /**
   * The candidate's domains and markets and the coverage report (R31). Suggestions, validation and
   * gap wording come from the server; this panel only shows them and sends the candidate's choice.
   */
  let {
    api,
    profileId,
    onshowcatalogue,
  }: { api: JobsApi; profileId: string; onshowcatalogue: (domain: string, market: string) => void } = $props();

  let targets = $state<JobTargetsView | null>(null);
  let coverage = $state<CoverageView | null>(null);
  let loadError = $state<string | null>(null);
  let editing = $state(false);
  let domains = $state<string[]>([]);
  let markets = $state<string[]>([]);
  let saving = $state(false);
  let saveError = $state<string | null>(null);
  let message = $state('');
  let heading: HTMLElement | undefined = $state();

  const evidence = $derived(new Map((targets?.suggestions?.domains ?? []).concat(targets?.suggestions?.markets ?? []).map((s) => [s.value, s.evidence])));
  const gapCells = $derived(coverage?.cells.filter((c) => !c.covered) ?? []);

  async function load(): Promise<void> {
    try {
      const next = await api.getJobTargets(profileId);
      targets = next;
      loadError = null;
      if (next.confirmed) {
        domains = [...next.domains];
        markets = [...next.markets];
        editing = false;
        await loadCoverage();
      } else {
        domains = next.suggestions?.domains.filter((s) => s.selected).map((s) => s.value) ?? [];
        markets = next.suggestions?.markets.filter((s) => s.selected).map((s) => s.value) ?? [];
        editing = true;
      }
    } catch (e) {
      loadError = e instanceof Error ? e.message : 'The domains and markets could not be loaded.';
    }
  }

  async function loadCoverage(): Promise<void> {
    try {
      coverage = await api.getJobCoverage(profileId);
    } catch (e) {
      coverage = null;
      loadError = e instanceof Error ? e.message : 'The coverage report could not be loaded.';
    }
  }

  onMount(() => { void load(); });

  /** Recount coverage after the board list changed. */
  export function refresh(): void {
    if (targets?.confirmed) void loadCoverage();
  }

  function toggle(list: string[], value: string, on: boolean): string[] {
    return on ? [...list.filter((v) => v !== value), value] : list.filter((v) => v !== value);
  }

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!targets) return;
    saving = true;
    saveError = null;
    try {
      targets = await api.saveJobTargets(profileId, domains, markets, targets.revision ?? null);
      editing = false;
      message = 'Saved the domains and markets.';
      await loadCoverage();
      await tick();
      heading?.focus();
    } catch (e) {
      saveError = e instanceof ApiError && e.status === 409
        ? 'The domains and markets changed in another window. Reload the page and choose again.'
        : e instanceof Error ? e.message : 'The domains and markets could not be saved.';
    } finally {
      saving = false;
    }
  }

  function cancel(): void {
    if (!targets) return;
    domains = [...targets.domains];
    markets = [...targets.markets];
    saveError = null;
    editing = false;
  }

  const cell = (domain: string, market: string) => coverage?.cells.find((c) => c.domain === domain && c.market === market);
</script>

<section class="jobs-targets" aria-labelledby="jobs-targets-h">
  <h2 id="jobs-targets-h" bind:this={heading} tabindex="-1">What to search for</h2>
  <p class="vh" role="status" aria-live="polite">{message}</p>
  {#if loadError}
    <div class="banner bad" role="alert"><span>{loadError}</span><button class="linkbtn" onclick={load}>Try again</button></div>
  {:else if !targets}
    <p class="muted" role="status">Loading the domains and markets</p>
  {:else if editing}
    <form class="jobs-targets-form" onsubmit={save} novalidate>
      {#if targets.notice}
        <div class="banner warn" role="note"><span>{targets.notice}</span></div>
      {/if}
      {#if !targets.confirmed}
        <p class="muted">Suggested from this profile's roles, skills and locations. Confirm or change them; they decide which boards the coverage report expects.</p>
      {/if}
      {#if saveError}<p class="err" role="alert">{saveError}</p>{/if}
      <fieldset>
        <legend>Domains</legend>
        <div class="jobs-target-options">
          {#each targets.domain_options as option (option.value)}
            <label class="check">
              <input type="checkbox" checked={domains.includes(option.value)} onchange={(e) => (domains = toggle(domains, option.value, e.currentTarget.checked))} />
              <span>{option.label}{#if evidence.get(option.value)?.length}<span class="muted small">{' · '}{evidence.get(option.value)?.join(', ')}</span>{/if}</span>
            </label>
          {/each}
        </div>
      </fieldset>
      <fieldset>
        <legend>Markets</legend>
        <div class="jobs-target-options">
          {#each targets.market_options as option (option.value)}
            <label class="check">
              <input type="checkbox" checked={markets.includes(option.value)} onchange={(e) => (markets = toggle(markets, option.value, e.currentTarget.checked))} />
              <span>{option.label}{#if evidence.get(option.value)?.length}<span class="muted small">{' · '}{evidence.get(option.value)?.join(', ')}</span>{/if}</span>
            </label>
          {/each}
        </div>
      </fieldset>
      <div class="jobs-inline-actions">
        <button type="submit" class="btn primary" disabled={saving}>{saving ? 'Saving' : targets.confirmed ? 'Save domains and markets' : 'Confirm domains and markets'}</button>
        {#if targets.confirmed}<button type="button" class="btn quiet" onclick={cancel}>Cancel</button>{/if}
      </div>
    </form>
  {:else}
    <div class="jobs-inline-actions">
      <p class="small">
        {targets.domain_options.filter((o) => targets?.domains.includes(o.value)).map((o) => o.label).join(', ')}
        <span class="muted">in</span>
        {targets.market_options.filter((o) => targets?.markets.includes(o.value)).map((o) => o.label).join(', ')}
      </p>
      <button type="button" class="btn quiet" onclick={() => (editing = true)}>Change domains and markets</button>
    </div>
    {#if coverage}
      <div class="jobs-coverage-wrap">
        <table class="jobs-coverage" aria-describedby="jobs-coverage-note">
          <caption class="vh">Boards per domain and market</caption>
          <thead>
            <tr><th scope="col">Domain</th>{#each coverage.markets as m (m.value)}<th scope="col">{m.label}</th>{/each}</tr>
          </thead>
          <tbody>
            {#each coverage.domains as d (d.value)}
              <tr>
                <th scope="row">{d.label}</th>
                {#each coverage.markets as m (m.value)}
                  {@const c = cell(d.value, m.value)}
                  <td class:gap={c && !c.covered}>
                    {#if c?.covered}
                      <span title={[...c.boards, ...c.aggregators].map((b) => b.label).join(', ')}>{c.count}</span>
                    {:else}
                      <span class="chip warn">None</span>
                    {/if}
                    {#if c?.aggregator_note}
                      <span class="muted small jobs-coverage-via" title={c.aggregator_note}>+ {c.aggregators.map((a) => a.label).join(', ')}</span>
                    {/if}
                  </td>
                {/each}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      <p id="jobs-coverage-note" class="muted small">{coverage.note}</p>
      {#if gapCells.length}
        <ul class="jobs-gaps" aria-label="Coverage gaps">
          {#each gapCells as c (`${c.domain}-${c.market}`)}
            <li>
              <span class="small">{c.gap_message}</span>
              {#if c.catalogue_available}
                <button type="button" class="btn quiet" onclick={() => onshowcatalogue(c.domain, c.market)}>Browse the catalogue<span class="vh"> for {c.domain_label} in {c.market_label}</span></button>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
      {#if coverage.unclassified.length}
        <p class="muted small">Boards added by name: {coverage.unclassified.map((b) => b.label).join(', ')}.</p>
      {/if}
    {/if}
  {/if}
</section>
