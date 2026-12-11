<script lang="ts">
  import type { JobResultView } from '../../api/generated';
  import { freshnessNote, metaLine, postedLabel } from '../../lib/jobs';
  import type { ShortlistState } from '../../lib/shortlist.svelte';
  import MatchDetails from './MatchDetails.svelte';
  import ShortlistActions from './ShortlistActions.svelte';

  let { result, shortlist = null, runId = null }: {
    result: JobResultView | null; shortlist?: ShortlistState | null; runId?: string | null;
  } = $props();
</script>

<aside class="jobs-preview" aria-label="Posting preview">
  {#if result}
    <h2>{result.job.title}</h2>
    <p class="jobs-meta">{metaLine(result.job)}</p>
    <p class="jobs-tags">
      <span class="muted">Source: {result.source_label}</span>
      <span class="muted">{postedLabel(result.job.posted_at)}</span>
      {#if result.mark?.new}<span class="chip new">New</span>{/if}
      {#if freshnessNote(result.mark?.freshness)}<span class="tag stale">{freshnessNote(result.mark?.freshness)}</span>{/if}
    </p>
    {#if shortlist}<ShortlistActions {result} {shortlist} {runId} idPrefix="jobs-preview-sl" />{/if}
    <MatchDetails {result} />
    <h3>Posting text</h3>
    {#if result.has_description}
      <!-- A scrollable region must be reachable by keyboard (WCAG 2.1.1). -->
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="jobs-desc" tabindex="0" role="region" aria-label="Posting text">{result.job.description}</div>
    {:else}
      <p class="muted">The source published no description. After you choose this posting, paste it into New application.</p>
    {/if}
  {:else}
    <p class="muted">Choose Preview on a result to read it here.</p>
  {/if}
</aside>
