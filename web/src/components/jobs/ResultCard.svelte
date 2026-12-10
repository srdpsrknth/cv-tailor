<script lang="ts">
  import type { JobResultView } from '../../api/generated';
  import { metaLine, postedLabel, signalCountLabel, tone, useHint } from '../../lib/jobs';
  import MatchDetails from './MatchDetails.svelte';

  let {
    result,
    wide,
    selected,
    onselect,
    onuse,
  }: { result: JobResultView; wide: boolean; selected: boolean; onselect: () => void; onuse: () => void } = $props();

  const hint = $derived(useHint(result));
  const meta = $derived(metaLine(result.job));
  const id = $derived(`job-${result.rank}`);
</script>

<article class="jobs-card" class:selected aria-labelledby="{id}-t">
  <div class="jobs-card-head">
    <h3 id="{id}-t">
      <span class="jobs-rank">{result.rank}.</span>
      {#if result.job.url}
        <a href={result.job.url} target="_blank" rel="noopener noreferrer">{result.job.title}<span class="vh"> (opens the posting in a new tab)</span></a>
      {:else}
        {result.job.title}
      {/if}
    </h3>
    <span class="chip {tone(result.eligibility_tone)}">{result.eligibility_label}</span>
  </div>
  {#if meta}<p class="jobs-meta">{meta}</p>{/if}
  <p class="jobs-tags">
    <span class="muted">Source: {result.source_label}</span>
    <span class="muted">{postedLabel(result.job.posted_at)}</span>
    {#if result.location_confidence !== 'verified'}<span class="tag">{result.location_label}</span>{/if}
    {#if result.posting_language !== 'en'}<span class="tag">{result.posting_language_label}</span>{/if}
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
</article>
