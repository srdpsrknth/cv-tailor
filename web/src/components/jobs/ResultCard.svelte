<script lang="ts">
  import type { JobResult } from '../../api/generated';
  import { eligibilityView, postedLabel, signalSummary, sourceTagText, useHint } from '../../lib/jobs';
  import MatchDetails from './MatchDetails.svelte';

  let {
    result,
    index,
    wide,
    selected,
    onselect,
    onuse,
  }: { result: JobResult; index: number; wide: boolean; selected: boolean; onselect: () => void; onuse: () => void } = $props();

  const eligibility = $derived(eligibilityView(result.eligibility));
  const hint = $derived(useHint(result));
  const meta = $derived(
    [result.job.company, result.job.location_raw, result.job.remote && result.job.remote !== 'unknown' ? `Remote: ${result.job.remote}` : '']
      .filter(Boolean)
      .join(' · '),
  );
</script>

<article class="jobs-card" class:sample={result.is_sample} class:selected data-sample={result.is_sample} aria-labelledby="job-t-{index}">
  <div class="jobs-card-head">
    <h3 id="job-t-{index}">
      <a href={result.job.url} target="_blank" rel="noopener noreferrer">{result.job.title}<span class="vh"> (opens the posting in a new tab)</span></a>
    </h3>
    <span class="chip {eligibility.tone}">{eligibility.text}</span>
  </div>
  {#if meta}<p class="jobs-meta">{meta}</p>{/if}
  <p class="jobs-tags">
    {#if result.is_sample}<span class="tag sample">Sample board</span>{/if}
    <span class="muted">Source: {result.source_label}</span>
    <span class="muted">{postedLabel(result.job.posted_at)}</span>
  </p>
  <p class="jobs-signals">{signalSummary(result)}</p>
  {#if result.duplicates.length}
    <p class="muted small">Also listed on {result.duplicates.map((d) => d.label).join(', ')}.</p>
  {/if}
  {#if !wide}
    <details class="jobs-more">
      <summary>Why it matched and what to check</summary>
      <MatchDetails {result} />
    </details>
  {/if}
  <div class="jobs-actions">
    <button type="button" class="btn primary" onclick={onuse} aria-describedby={hint ? `job-h-${index}` : undefined}>
      Use this posting<span class="vh">: {result.job.title}, {result.job.company}</span>
    </button>
    {#if wide}
      <button type="button" class="btn" aria-pressed={selected} onclick={onselect}>
        {selected ? 'Previewing' : 'Preview'}<span class="vh">: {result.job.title}</span>
      </button>
    {/if}
  </div>
  {#if hint}<p id="job-h-{index}" class="muted small">{hint}</p>{/if}
</article>
