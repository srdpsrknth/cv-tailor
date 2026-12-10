<script lang="ts">
  import { onMount, tick } from 'svelte';
  import type { ApplicationHealth, ApplicationSummary } from '../api/generated';
  import type { ApiClient } from '../api/types';
  import Mark from '../components/library/Mark.svelte';
  import Preview from '../components/library/Preview.svelte';
  import {
    countLabel, filterRows, formatCost, HEALTH_LABEL, isFiltered, mergeRows, moveIndex, NO_FILTER, overLimit, sortRows,
    statusOptions, type Filter, type SortDir, type SortKey,
  } from '../lib/library';
  import { healthMark, statusMark } from '../lib/librarymarks';
  import { dateLabel } from '../lib/reviewdata';
  import { workspaceHref } from '../lib/routes';
  import { conflictLine } from '../lib/conflicts';
  import { planStageChange, STAGE_ACTION, STAGE_LABEL, stageMark, stageNotice, STAGES, type Stage } from '../lib/stage';

  /**
   * The Library (WP8): every saved application as a sortable, filterable table with a health column.
   * Health comes from the free, offline `applications check` route and loads after the rows, so the
   * table is usable at once. Status is today's computed value. Stage is the candidate's own note (in progress, sent, not sending),
   * set per row or for several at once; it changes only a small file beside the application, never a document.
   */
  let { api, profileId, candidateName }: { api: ApiClient; profileId: string; candidateName: string } = $props();

  let apps = $state<ApplicationSummary[]>([]);
  let health = $state<ApplicationHealth[] | null>(null);
  let healthState = $state<'loading' | 'ready' | 'error'>('loading');
  let loading = $state(true);
  let error = $state<string | null>(null);

  let filter = $state<Filter>({ ...NO_FILTER });
  let sortKey = $state<SortKey>('created');
  let sortDir = $state<SortDir>('desc');
  let selectedId = $state<string | null>(null);
  let announcement = $state('');
  let picked = $state<Set<string>>(new Set());
  let busy = $state(false);
  /** The last stage change, with what it replaced so it can be undone. */
  let notice = $state<{ text: string; undo: Record<string, Stage> | null; failed: boolean } | null>(null);
  let filterInput: HTMLInputElement | undefined = $state();
  let table: HTMLTableSectionElement | undefined = $state();

  const all = $derived(mergeRows(apps, health));
  const visible = $derived(sortRows(filterRows(all, filter), sortKey, sortDir));
  const statuses = $derived(statusOptions(all));
  const filtered = $derived(isFiltered(filter));
  const total = $derived(countLabel(visible.length, all.length, filtered));
  // Only rows still shown can be acted on, so a filter never hides what a bulk change touches.
  const pickedRows = $derived(visible.filter((r) => picked.has(r.job_id)));
  const allPicked = $derived(visible.length > 0 && pickedRows.length === visible.length);
  const previewRow = $derived(visible.find((r) => r.job_id === selectedId) ?? visible[0] ?? null);

  const COLUMNS: { key: SortKey; label: string; hint?: string; cls?: string; first?: SortDir }[] = [
    { key: 'company', label: 'Company' },
    { key: 'title', label: 'Role' },
    { key: 'country', label: 'Country', cls: 'c-country' },
    { key: 'created', label: 'Created', cls: 'c-created', first: 'desc' },
    { key: 'status', label: 'Status' },
    { key: 'stage', label: 'Stage' },
    { key: 'pages', label: 'Pages', hint: 'CV, letter', cls: 'n', first: 'desc' },
    { key: 'cost', label: 'Cost', cls: 'n', first: 'desc' },
    { key: 'health', label: 'Health' },
  ];
  const labelOf = (key: SortKey) => COLUMNS.find((c) => c.key === key)!.label;

  async function load(): Promise<void> {
    loading = true;
    error = null;
    try {
      apps = await api.listApplications(profileId);
    } catch (e) {
      error = e instanceof Error ? e.message : 'The library could not be loaded.';
    } finally {
      loading = false;
    }
    void loadHealth();
  }

  async function loadHealth(): Promise<void> {
    healthState = 'loading';
    try {
      health = await api.libraryHealth(profileId);
      healthState = 'ready';
    } catch {
      health = null;
      healthState = 'error';
    }
  }

  onMount(() => { void load(); });

  function sortBy(key: SortKey): void {
    if (key === sortKey) sortDir = sortDir === 'asc' ? 'desc' : 'asc';
    else {
      sortKey = key;
      sortDir = COLUMNS.find((c) => c.key === key)?.first ?? 'asc';
    }
  }

  const ariaSort = (key: SortKey) => (key !== sortKey ? 'none' : sortDir === 'asc' ? 'ascending' : 'descending');

  // One polite status message, after typing or sorting settles, so a screen reader hears the result once.
  let timer: ReturnType<typeof setTimeout> | undefined;
  $effect(() => {
    const count = visible.length;
    const total = all.length;
    const text = filtered
      ? `${count} of ${total} ${total === 1 ? 'application' : 'applications'} match. Sorted by ${labelOf(sortKey)}, ${sortDir === 'asc' ? 'ascending' : 'descending'}.`
      : `${total} ${total === 1 ? 'application' : 'applications'}. Sorted by ${labelOf(sortKey)}, ${sortDir === 'asc' ? 'ascending' : 'descending'}.`;
    clearTimeout(timer);
    timer = setTimeout(() => { announcement = text; }, 300);
    return () => clearTimeout(timer);
  });

  function rowLinks(): HTMLAnchorElement[] {
    return table ? [...table.querySelectorAll<HTMLAnchorElement>('a[data-row-link]')] : [];
  }

  function focusRow(delta: 1 | -1): void {
    const links = rowLinks();
    const current = links.findIndex((a) => a === document.activeElement);
    const next = moveIndex(current, delta, links.length);
    if (next >= 0) links[next].focus();
  }

  // J and K (and the arrow keys) move between rows only while focus is already in the table body.
  function onTableKey(event: KeyboardEvent): void {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    // The checkboxes and stage pickers keep their own keys.
    if (!(event.target as HTMLElement).closest('a[data-row-link]')) return;
    const key = event.key.toLowerCase();
    if (key === 'j' || event.key === 'ArrowDown') { event.preventDefault(); focusRow(1); }
    else if (key === 'k' || event.key === 'ArrowUp') { event.preventDefault(); focusRow(-1); }
    else if (event.key === 'Home') { event.preventDefault(); rowLinks()[0]?.focus(); }
    else if (event.key === 'End') { event.preventDefault(); rowLinks().at(-1)?.focus(); }
  }

  function onFilterKey(event: KeyboardEvent): void {
    if (event.key === 'ArrowDown') { event.preventDefault(); rowLinks()[0]?.focus(); }
    else if (event.key === 'Escape' && filter.text) { event.preventDefault(); filter.text = ''; }
  }

  function togglePick(id: string, on: boolean): void {
    const next = new Set(picked);
    if (on) next.add(id); else next.delete(id);
    picked = next;
  }

  function togglePickAll(on: boolean): void {
    picked = on ? new Set(visible.map((r) => r.job_id)) : new Set();
  }

  async function saveStages(ids: string[], stage: Stage): Promise<string[]> {
    const results = await Promise.allSettled(ids.map((id) => api.setApplicationStage(profileId, id, stage)));
    const saved = new Map<string, string | null>();
    results.forEach((r, i) => { if (r.status === 'fulfilled') saved.set(ids[i], r.value.stage_changed_at ?? null); });
    apps = apps.map((a) => (saved.has(a.job_id) ? { ...a, stage, stage_changed_at: saved.get(a.job_id) } : a));
    return [...saved.keys()];
  }

  /** Mark one or several applications. Reversible with the Undo button in the notice; no document is touched. */
  async function setStage(ids: string[], stage: Stage): Promise<void> {
    const plan = planStageChange(apps, ids, stage);
    if (plan.targets.length === 0) {
      notice = { text: `Already ${STAGE_LABEL[stage].toLowerCase()}. Nothing changed.`, undo: null, failed: false };
      return;
    }
    busy = true;
    const done = await saveStages(plan.targets, stage);
    busy = false;
    const failed = plan.targets.length - done.length;
    const first = all.find((r) => r.job_id === done[0])?.company ?? '';
    const undo = Object.fromEntries(done.map((id) => [id, plan.previous[id]]));
    notice = {
      text: `${done.length > 0 ? stageNotice(done.length, stage, first) : ''}${failed > 0 ? ` ${failed} could not be saved; they keep their old stage.` : ''}`.trim(),
      undo: done.length > 0 ? undo : null,
      failed: failed > 0,
    };
    picked = new Set([...picked].filter((id) => !done.includes(id)));
  }

  async function undoStage(): Promise<void> {
    const undo = notice?.undo;
    if (!undo) return;
    busy = true;
    const byStage = new Map<Stage, string[]>();
    for (const [id, before] of Object.entries(undo)) byStage.set(before, [...(byStage.get(before) ?? []), id]);
    let restored = 0;
    for (const [stage, ids] of byStage) restored += (await saveStages(ids, stage)).length;
    busy = false;
    const count = Object.keys(undo).length;
    notice = { text: restored === count ? `Undone. ${count === 1 ? 'The application is' : `${count} applications are`} back as they were.` : `Only ${restored} of ${count} could be restored.`, undo: null, failed: restored !== count };
  }

  function selectFromFocus(event: FocusEvent): void {
    const row = (event.target as HTMLElement).closest<HTMLElement>('tr[data-job]');
    if (row?.dataset.job) selectedId = row.dataset.job;
  }

  function selectFromClick(event: MouseEvent): void {
    const row = (event.target as HTMLElement).closest<HTMLElement>('tr[data-job]');
    if (row?.dataset.job) selectedId = row.dataset.job;
  }

  function openFromDoubleClick(event: MouseEvent): void {
    const row = (event.target as HTMLElement).closest<HTMLElement>('tr[data-job]');
    if (row?.dataset.job) location.hash = workspaceHref(row.dataset.job);
  }

  async function clearFilter(): Promise<void> {
    filter = { ...NO_FILTER };
    await tick();
    filterInput?.focus();
  }
</script>

<section class="view lib" aria-labelledby="screen-title">
  <div class="wshead">
    <div>
      <h1 id="screen-title" tabindex="-1">Library</h1>
      <p class="sub">{#if !loading && !error && apps.length > 0}<strong class="count" data-testid="lib-count">{total}.</strong> {/if}Every application saved for {candidateName}. Health is checked against your current profile and rules; the check is free and uses no model.</p>
    </div>
    {#if !loading && !error && apps.length > 0}
      <div class="tools" role="search" aria-label="Find applications">
        <label class="field-inline" for="lib-filter">Filter
          <input id="lib-filter" type="search" bind:this={filterInput} bind:value={filter.text} onkeydown={onFilterKey}
                 placeholder="Company, role or country" autocomplete="off" spellcheck="false" />
        </label>
        <label class="field-inline" for="lib-status">Status
          <select id="lib-status" bind:value={filter.status}>
            <option value="">All</option>
            {#each statuses as status}<option value={status}>{status}</option>{/each}
          </select>
        </label>
        <label class="field-inline" for="lib-stage">Stage
          <select id="lib-stage" bind:value={filter.stage}>
            <option value="">All</option>
            {#each STAGES as stage}<option value={stage}>{STAGE_LABEL[stage]}</option>{/each}
          </select>
        </label>
      </div>
    {/if}
  </div>

  {#if loading}
    <p class="muted" role="status">Loading applications</p>
  {:else if error}
    <div class="banner warn" role="alert"><span>The library could not be loaded. {error}</span><button class="linkbtn" onclick={load}>Try again</button></div>
  {:else if apps.length === 0}
    <div class="empty">
      <h2>No applications yet</h2>
      <p>When you generate an application for {candidateName}, it is saved here with its documents, a health check and its cost.</p>
      <p><a class="btn primary" href="#new">Start an application</a></p>
    </div>
  {:else}
    {#if healthState === 'error'}
      <div class="banner warn" role="alert"><span>Health could not be checked, so that column is empty. The rest of the table is unaffected.</span><button class="linkbtn" onclick={loadHealth}>Check again</button></div>
    {/if}
    <p class="vh" role="status">{announcement}</p>
      {#if notice}
        <div class="banner" class:warn={notice.failed} role="status" data-testid="stage-notice">
          <span>{notice.text}</span>
          <span class="banner-actions">
            {#if notice.undo}<button class="linkbtn" onclick={undoStage} disabled={busy}>Undo</button>{/if}
            <button class="linkbtn" onclick={() => (notice = null)}>Dismiss</button>
          </span>
        </div>
      {/if}
    <div class="lib-grid">
      <div class="lib-main">
        {#if visible.length === 0}
          <div class="empty zero">
            <h2>No applications match</h2>
            <p>
              {#if filter.text.trim()}Nothing for “{filter.text.trim()}”{filter.status ? ` with status ${filter.status}` : ''}{filter.stage ? ` marked ${STAGE_LABEL[filter.stage].toLowerCase()}` : ''}.{:else if filter.status}Nothing has the status {filter.status}{filter.stage ? ` and marked ${STAGE_LABEL[filter.stage].toLowerCase()}` : ''}.{:else}Nothing is marked {STAGE_LABEL[filter.stage || 'in_progress'].toLowerCase()}.{/if}
              {all.length} saved {all.length === 1 ? 'application is' : 'applications are'} hidden by the filter.
            </p>
            <p><button class="btn" onclick={clearFilter}>Clear the filter</button></p>
          </div>
        {:else}
          {#if pickedRows.length > 0}
            <div class="bulk" role="group" aria-label="Change the stage of the selected applications">
              <span class="bulk-n">{pickedRows.length} selected</span>
              {#each ['sent', 'not_sending', 'in_progress'] as stage (stage)}
                <button type="button" class="btn" disabled={busy} onclick={() => setStage(pickedRows.map((r) => r.job_id), stage as Stage)}>{STAGE_ACTION[stage as Stage]}</button>
              {/each}
              <button type="button" class="linkbtn" onclick={() => togglePickAll(false)}>Clear selection</button>
              <span class="bulk-note muted">Only a note beside each application changes. Documents are untouched, and you can undo.</span>
            </div>
          {/if}
          <div class="tbl-wrap lib-wrap">
            <table class="lib" aria-describedby="lib-keys">
              <caption class="vh">Saved applications for {candidateName}</caption>
              <thead>
                <tr>
                  <th scope="col" class="c-pick"><input type="checkbox" aria-label="Select all shown applications" checked={allPicked} onchange={(e) => togglePickAll(e.currentTarget.checked)} /></th>
                  {#each COLUMNS as col}
                    <th scope="col" class={col.cls} aria-sort={ariaSort(col.key)}>
                      <button type="button" class="sorter" onclick={() => sortBy(col.key)}>
                        <span>{col.label}{#if col.hint}<span class="vh">, {col.hint}</span>{/if}</span>
                        {#if col.hint}<span class="hint" aria-hidden="true">{col.hint}</span>{/if}
                        <svg class="caret" data-on={col.key === sortKey} data-dir={sortDir} width="8" height="8" viewBox="0 0 8 8" aria-hidden="true" focusable="false"><path d="M4 0.5 7.5 6.5H0.5z" fill="currentColor" /></svg>
                      </button>
                    </th>
                  {/each}
                </tr>
              </thead>
              <!-- Rows are plain: the company link is the one tab stop and the keyboard path. The row handlers
                   below only mirror what the link already offers (select on click, open on double-click). -->
              <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
              <tbody bind:this={table} onkeydown={onTableKey} onfocusin={selectFromFocus} onclick={selectFromClick} ondblclick={openFromDoubleClick}>
                {#each visible as row (row.job_id)}
                  {@const hm = healthMark(row.health)}
                  {@const sm = statusMark(row.status)}
                  {@const stm = stageMark(row.stage)}
                  <tr data-job={row.job_id} data-selected={row.job_id === selectedId}>
                    <td class="c-pick"><input type="checkbox" aria-label={`Select ${row.company}`} checked={picked.has(row.job_id)} onchange={(e) => togglePick(row.job_id, e.currentTarget.checked)} /></td>
                    <th scope="row" class="co"><a data-row-link href={workspaceHref(row.job_id)}>{row.company}</a></th>
                    <td class="role">
                      {row.title}
                      <span class="meta">{row.country || 'Country not recorded'} · {dateLabel(row.created_at)}</span>
                    </td>
                    <td class="c-country">{row.country || '–'}</td>
                    <td class="c-created">{dateLabel(row.created_at)}{#if row.date_source !== 'recorded'}<span class="muted"> (folder date)</span>{/if}</td>
                    <td><span class="st"><Mark shape={sm.shape} tone={sm.tone} />{row.status}</span></td>
                    <td>
                      <span class="st">
                        <Mark shape={stm.shape} tone={stm.tone} />
                        <!-- Not `disabled` while busy: an arrow key changes a closed select at once on Windows and
                             Linux, and disabling it would throw keyboard focus out. A change while busy is undone. -->
                        <select class="stage-pick" aria-label={`Stage of ${row.company}`} value={row.stage} aria-disabled={busy}
                                onchange={(e) => { if (busy) { e.currentTarget.value = row.stage ?? 'in_progress'; return; } void setStage([row.job_id], e.currentTarget.value as Stage); }}>
                          {#each STAGES as stage}<option value={stage}>{STAGE_LABEL[stage]}</option>{/each}
                        </select>
                      </span>
                    </td>
                    <td class="n">
                      {#if row.cv_pages === null && row.letter_pages === null}
                        <span aria-hidden="true">–</span><span class="vh">{healthState === 'loading' ? 'Checking' : 'No PDFs'}</span>
                      {:else}
                        <span aria-hidden="true"><span class:over={overLimit(row.cv_pages, row.cv_page_limit)}>{row.cv_pages ?? '–'}</span> · <span class:over={overLimit(row.letter_pages, row.letter_page_limit)}>{row.letter_pages ?? '–'}</span></span>
                        <span class="vh">CV {row.cv_pages ?? 'none'}{overLimit(row.cv_pages, row.cv_page_limit) ? `, over the limit of ${row.cv_page_limit}` : ''}; cover letter {row.letter_pages ?? 'none'}{overLimit(row.letter_pages, row.letter_page_limit) ? `, over the limit of ${row.letter_page_limit}` : ''}</span>
                      {/if}
                    </td>
                    <td class="n">
                      {#if row.cost_usd === null}<span aria-hidden="true">–</span><span class="vh">Not recorded</span>{:else}{formatCost(row.cost_usd)}{/if}
                    </td>
                    <td class="hcell">
                      {#if row.health}
                        <span class="st"><Mark shape={hm.shape} tone={hm.tone} />{HEALTH_LABEL[row.health]}</span>
                        {#if row.health === 'stale' || row.health === 'check_failed'}<span class="why">{row.note}</span>{/if}
                      {:else}
                        <span class="muted">{healthState === 'error' ? 'Unavailable' : 'Checking'}</span>
                      {/if}
                      {#if row.conflicts.length > 0}
                        <span class="st sync" data-testid="row-sync-conflict"><Mark shape="triangle" tone="warn" />Sync conflict</span>
                        {#each row.conflicts as c (c.copy_file)}<span class="why">{conflictLine(c)}</span>{/each}
                      {/if}
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
          <p class="keys muted" id="lib-keys">With focus on a company: <kbd>J</kbd> and <kbd>K</kbd>, or the arrow keys, move between rows; <kbd>Enter</kbd> opens one.</p>
        {/if}
      </div>
      {#if previewRow}
        <aside class="lib-prev" aria-label="Selected application">
          <Preview row={previewRow} {healthState} />
        </aside>
      {/if}
    </div>
  {/if}
</section>

<style>
  @container (max-width: 800px) { .wshead { grid-template-columns: minmax(0, 1fr) } }
  .tools { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; min-width: 0 }
  .tools .field-inline { flex-wrap: nowrap }
  .tools input { height: 32px; border: 1px solid var(--ctl); border-radius: var(--radius); padding: 0 8px; background: var(--panel); color: var(--ink); width: min(240px, 100%); min-width: 0; flex: 1 1 auto }
  @container (max-width: 800px) { .tools { width: 100% } .tools .field-inline { flex: 1 1 220px } }
  .lib-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 24px; align-items: start }
  .lib-main { min-width: 0 }
  .lib-prev { display: none }
  @container (min-width: 1600px) {
    .lib-grid { grid-template-columns: minmax(0, 1fr) clamp(340px, 22%, 440px) }
    .lib-prev { display: grid; gap: 16px; position: sticky; top: calc(var(--top-h, 56px) + 16px); background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: 16px }
  }

  /* A scroll-edge shadow appears on the side that has more to scroll to, and fades as the edge is reached. */
  /* Positioned, so the visually hidden text inside cells is clipped with the table instead of widening the page. */
  .lib-wrap {
    position: relative;
    background:
      linear-gradient(to right, var(--panel) 30%, transparent) left center / 32px 100% no-repeat local,
      linear-gradient(to left, var(--panel) 30%, transparent) right center / 32px 100% no-repeat local,
      radial-gradient(farthest-side at 0 50%, var(--shadow-cue, rgb(20 24 26 / .28)), transparent) left center / 12px 100% no-repeat scroll,
      radial-gradient(farthest-side at 100% 50%, var(--shadow-cue, rgb(20 24 26 / .28)), transparent) right center / 12px 100% no-repeat scroll,
      var(--panel);
  }
  table.lib { min-width: 760px; font-size: var(--text-sm) }
  table.lib th, table.lib td { white-space: nowrap; padding: 0 16px; height: 44px; vertical-align: middle }
  table.lib tbody :is(th, td) { height: auto; min-height: 44px; padding-block: 6px }
  table.lib th.n { font-family: var(--ui); font-stretch: 100%; font-size: var(--text-xs) }
  table.lib tbody tr:last-child th { border-bottom: 0 }
  table.lib th[scope='row'] { font-weight: 600; color: var(--ink); text-align: left; font-size: var(--text-sm) }
  table.lib td.role { white-space: normal; min-width: 18ch; max-width: 34ch }
  table.lib td.hcell { white-space: normal; min-width: 16ch; max-width: 36ch }
  .co { position: sticky; left: 0; z-index: 1; background: var(--panel); box-shadow: 1px 0 0 var(--line) }
  .co a { color: var(--signal); text-underline-offset: 3px; display: inline-flex; align-items: center; min-height: 32px }
  .meta { display: none; color: var(--muted); font-size: var(--text-xs) }
  .why { display: block; color: var(--muted); font-size: var(--text-xs); margin-top: 2px }
  .st { display: inline-flex; align-items: center; gap: 8px }
  .count { font-weight: 600; color: var(--ink) }
  .c-pick { width: 1%; padding-inline: 12px 0 !important }
  .c-pick input { width: 18px; height: 18px; margin: 0; vertical-align: middle }
  .stage-pick { height: 32px; border: 1px solid var(--ctl); border-radius: var(--radius); background: var(--panel); color: var(--ink); font: inherit; padding: 0 6px }
  .bulk { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; padding: 8px 12px; margin-bottom: 8px; background: var(--signal-wash); border: 1px solid var(--line); border-radius: var(--radius) }
  .bulk-n { font-weight: 600 }
  .bulk-note { font-size: var(--text-xs); flex-basis: 100% }
  .over { color: var(--bad); font-weight: 600 }
  td.n { font-family: var(--num); font-variant-numeric: tabular-nums; font-size: var(--text-xs); font-stretch: 87.5% }

  .sorter { all: unset; cursor: pointer; display: inline-flex; gap: 6px; align-items: center; min-height: 32px; box-sizing: border-box }
  .sorter:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px }
  .hint { color: var(--muted); font-weight: 400 }
  .caret { opacity: 0; transition: opacity 80ms }
  .sorter:hover .caret { opacity: .35 }
  .caret[data-on='true'] { opacity: 1 }
  .caret[data-dir='desc'] { transform: rotate(180deg) }
  @media (prefers-reduced-motion: reduce) { .caret { transition: none } }

  tbody tr:hover :is(th, td) { background: var(--desk) }
  tbody tr[data-selected='true'] :is(th, td) { background: var(--signal-wash) }
  tbody tr[data-selected='true'] th { box-shadow: inset 3px 0 0 var(--signal), 1px 0 0 var(--line) }
  tbody tr:focus-within :is(th, td) { background: var(--signal-wash) }

  /* Below 1000px, Country and Created fold into the role cell so nothing is lost. */
  @media (max-width: 999px) {
    .c-country, .c-created { display: none }
    .meta { display: block; margin-top: 2px }
    table.lib { min-width: 640px }
  }

  .keys { font-size: var(--text-xs); margin-top: 12px }
  .empty { max-width: 560px; display: grid; gap: 8px; padding: 32px 0 }
  .empty.zero { padding: 24px 0 }
  .empty h2 { margin: 0 }
  .empty p { margin: 0 }
</style>
