<script lang="ts">
  import type { JobResult } from '../../api/generated';
  import { postedLabel } from '../../lib/jobs';
  import MatchDetails from './MatchDetails.svelte';

  let { result }: { result: JobResult | null } = $props();
</script>

<aside class="jobs-preview" aria-label="Posting preview">
  {#if result}
    <h2>{result.job.title}</h2>
    <p class="jobs-meta">{[result.job.company, result.job.location_raw].filter(Boolean).join(' · ')}</p>
    <p class="jobs-tags">
      {#if result.is_sample}<span class="tag sample">Sample board</span>{/if}
      <span class="muted">Source: {result.source_label}</span>
      <span class="muted">{postedLabel(result.job.posted_at)}</span>
    </p>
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
