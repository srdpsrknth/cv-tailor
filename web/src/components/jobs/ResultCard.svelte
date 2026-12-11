<script lang="ts">
  import type { JobResultView } from '../../api/generated';
  import { freshnessNote, metaLine, postedLabel, signalCountLabel, tone, useHint } from '../../lib/jobs';
  import type { ShortlistState } from '../../lib/shortlist.svelte';
  import MatchDetails from './MatchDetails.svelte';
  import ShortlistActions from './ShortlistActions.svelte';

  let {
    result,
    wide,
    selected,
    onselect,
    onuse,
    shortlist = null,
    runId = null,
  }: {
    result: JobResultView; wide: boolean; selected: boolean; onselect: () => void; onuse: () => void;
    /** WP5: the candidate's shortlist (R18); absent, the card has no shortlist actions. */
    shortlist?: ShortlistState | null; runId?: string | null;
  } = $props();

  const hint = $derived(useHint(result));
  const meta = $derived(metaLine(result.job));
  const id = $derived(`job-${result.rank}`);
  const status = $derived(shortlist ? shortlist.status(result) : (result.mark?.status ?? null));
  const stale = $derived(freshnessNote(result.mark?.freshness));
</script>

<article class="jobs-card" class:selected class:dismissed={status === 'dismissed'} aria-labelledby="{id}-t">
  <div class="jobs-card-head">
    <h3 id="{id}-t">
      <span class="jobs-rank">{result.rank}.</span>
      {#if result.job.url}
        <a href={result.job.url} target="_blank" rel="noopener noreferrer">{result.job.title}<span class="vh"> (opens the posting in a new tab)</span></a>
      {:else}
        {result.job.title}
      {/if}
    </h3>
    <span class="jobs-card-chips">
      {#if result.mark?.new}<span class="chip new">New</span>{/if}
      {#if status === 'saved' || status === 'applied'}<span class="chip saved">{status === 'saved' ? 'Saved' : 'Applied'}</span>{/if}
      <span class="chip {tone(result.eligibility_tone)}">{result.eligibility_label}</span>
    </span>
  </div>
  {#if meta}<p class="jobs-meta">{meta}</p>{/if}
  <p class="jobs-tags">
    <span class="muted">Source: {result.source_label}</span>
    <span class="muted">{postedLabel(result.job.posted_at)}</span>
    {#if result.location_confidence !== 'verified'}<span class="tag">{result.location_label}</span>{/if}
    {#if result.posting_language !== 'en'}<span class="tag">{result.posting_language_label}</span>{/if}
    {#if stale}<span class="tag stale">{stale}</span>{/if}
  </p>
  <p class="jobs-signals">{signalCountLabel(result.signals.length)}{result.signals.length ? `: ${result.signals.map((s) => s.label).join(', ')}` : ''}</p>
  {#if result.duplicates.length}
    <p class="muted small">Also listed on {result.duplicates.map((d) => d.label).join(', ')}.</p>
  {/if}
  {#if !wide}
    <details class="jobs-more">
      <summary>Why it is shown and what to check</summary>
      <MatchDetails {result} />
    </details>
  {/if}
  <div class="jobs-actions">
    <button type="button" class="btn primary" onclick={onuse} aria-describedby={hint ? `${id}-h` : undefined}>
      Use this posting<span class="vh">: {result.job.title}, {result.job.company}</span>
    </button>
    {#if wide}
      <button type="button" class="btn" aria-pressed={selected} onclick={onselect}>
        {selected ? 'Previewing' : 'Preview'}<span class="vh">: {result.job.title}</span>
      </button>
    {/if}
  </div>
  {#if hint}<p id="{id}-h" class="muted small">{hint}</p>{/if}
  {#if shortlist}<ShortlistActions {result} {shortlist} {runId} idPrefix="{id}-sl" />{/if}
</article>
