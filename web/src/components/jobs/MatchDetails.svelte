<script lang="ts">
  import type { JobResult } from '../../api/generated';
  import { eligibilityView, expiryLabel } from '../../lib/jobs';

  let { result }: { result: JobResult } = $props();
  const eligibility = $derived(eligibilityView(result.eligibility));
  const expiry = $derived(expiryLabel(result.expiry));
</script>

<div class="jobs-details">
  <p><b>{eligibility.text}.</b> {eligibility.meaning}</p>

  {#if result.blockers.length}
    <h4>What to check</h4>
    <ul>
      {#each result.blockers as blocker}
        <li><b>{blocker.severity === 'ineligible' ? 'Cannot apply:' : 'Check first:'}</b> {blocker.detail}</li>
      {/each}
    </ul>
  {/if}

  <h4>Why it matched</h4>
  {#if result.evidence.length}
    <ul>
      {#each result.evidence as item}<li>{item.detail}</li>{/each}
    </ul>
  {:else}
    <p class="muted">No named match reasons. It is shown without a preference ranking.</p>
  {/if}

  {#if result.unmatched_keywords.length}
    <p class="muted">Keywords not found: {result.unmatched_keywords.join(', ')}</p>
  {/if}

  {#if result.unknowns.length}
    <h4>Not stated by the source</h4>
    <ul>
      {#each result.unknowns as unknown}<li>{unknown}</li>{/each}
    </ul>
  {/if}

  {#if result.duplicates.length}
    <h4>Also listed on</h4>
    <ul>
      {#each result.duplicates as dup}
        <li><a href={dup.url} target="_blank" rel="noopener noreferrer">{dup.label}<span class="vh"> (opens in a new tab)</span></a></li>
      {/each}
    </ul>
  {/if}

  {#if expiry}
    <h4>Still open?</h4>
    <p>{expiry}. <span class="muted">{result.expiry?.reason}</span></p>
  {/if}
</div>
