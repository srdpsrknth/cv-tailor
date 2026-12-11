<script lang="ts">
  import type { JobResultView } from '../../api/generated';
  import { metaLine, postedLabel } from '../../lib/jobs';
  import MatchDetails from './MatchDetails.svelte';

  let { result }: { result: JobResultView | null } = $props();
</script>

<aside class="jobs-preview" aria-label="Posting preview">
  {#if result}
    <h2>{result.job.title}</h2>
    <p class="jobs-meta">{metaLine(result.job)}</p>
    <p class="jobs-tags">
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
      <p class="muted">The source published no description. After you choose this posting, New application tries to read it from the posting page; if the site does not allow that, paste it there.</p>
    {/if}
  {:else}
    <p class="muted">Choose Preview on a result to read it here.</p>
  {/if}
</aside>
