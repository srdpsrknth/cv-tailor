<script lang="ts">
  import { dateLabel } from '../../lib/reviewdata';
  import { formatCost, HEALTH_LABEL, overLimit, pagesText, type LibraryRow } from '../../lib/library';
  import { healthMark, statusMark } from '../../lib/librarymarks';
  import { workspaceHref } from '../../lib/routes';
  import { conflictLine } from '../../lib/conflicts';
  import Mark from './Mark.svelte';

  /** The selected row's summary, shown beside the table on wide screens. */
  let { row, healthState }: { row: LibraryRow; healthState: 'loading' | 'ready' | 'error' } = $props();
  const hm = $derived(healthMark(row.health));
  const sm = $derived(statusMark(row.status));
</script>

<div class="head">
  <h2>{row.company}</h2>
  <p class="muted">{row.title}</p>
</div>
<dl>
  <dt>Country</dt><dd>{row.country || 'Not recorded'}</dd>
  <dt>Created</dt><dd>{dateLabel(row.created_at)}{row.date_source === 'recorded' ? '' : ' (folder date)'}</dd>
  <dt>Status</dt><dd><span class="st"><Mark shape={sm.shape} tone={sm.tone} />{row.status}</span></dd>
  <dt>CV</dt><dd class:over={overLimit(row.cv_pages, row.cv_page_limit)}>{pagesText(row.cv_pages, row.cv_page_limit)}</dd>
  <dt>Cover letter</dt><dd class:over={overLimit(row.letter_pages, row.letter_page_limit)}>{pagesText(row.letter_pages, row.letter_page_limit)}</dd>
  <dt>Cost</dt><dd class="num">{formatCost(row.cost_usd)}</dd>
  <dt>Health</dt>
  <dd>
    {#if row.health}
      <span class="st"><Mark shape={hm.shape} tone={hm.tone} />{HEALTH_LABEL[row.health]}</span>
      {#if row.problems.length > 1}
        <ul class="problems">{#each row.problems as problem}<li>{problem}</li>{/each}</ul>
      {:else if row.note}
        <div class="note">{row.note}</div>
      {/if}
    {:else}
      <span class="muted">{healthState === 'error' ? 'Health could not be checked.' : 'Checking'}</span>
    {/if}
  </dd>
  {#if row.conflicts.length > 0}
    <dt>Sync conflict</dt>
    <dd>
      <ul class="problems">{#each row.conflicts as c (c.copy_file)}<li>{conflictLine(c)}</li>{/each}</ul>
      <div class="note">Open the workspace to choose which version to keep.</div>
    </dd>
  {/if}
</dl>
{#if row.files.length}
  <div class="files">
    <span class="muted">Files</span>
    {#each row.files as file}<span>{file}</span>{/each}
  </div>
{/if}
<!-- WP8 leaves room here for a user-set tracking status (ADR 0031: deferred). -->
<div class="acts"><a class="btn primary" href={workspaceHref(row.job_id)}>Open workspace</a></div>

<style>
  .head h2 { overflow-wrap: anywhere }
  .head p { font-size: var(--text-sm) }
  dl { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 6px 12px; margin: 0; font-size: var(--text-sm) }
  dt { color: var(--muted) }
  dd { margin: 0; overflow-wrap: anywhere }
  dd.over { color: var(--bad); font-weight: 600 }
  .st { display: inline-flex; align-items: center; gap: 8px }
  .note { color: var(--muted); font-size: var(--text-xs); margin-top: 2px }
  .problems { margin: 4px 0 0; padding-left: 16px; color: var(--muted); font-size: var(--text-xs) }
  .files { display: grid; gap: 4px; font-size: var(--text-sm) }
</style>
