<script lang="ts">
  import type { JobResultView } from '../../api/generated';

  /** Why a posting is shown and what to check (R16, R11): all reasons arrive from the server. */
  let { result }: { result: JobResultView } = $props();
</script>

<div class="jobs-details">
  <p><b>{result.eligibility_label}.</b> {result.eligibility_meaning}</p>

  {#if result.findings.length}
    <h4>What to check</h4>
    <ul>
      {#each result.findings as finding (finding.code + finding.detail)}
        <li>
          <b>{finding.eligibility === 'ineligible' ? 'Rules you out:' : 'Check first:'}</b> {finding.detail}
          {#if finding.evidence}<span class="muted"> The posting says “{finding.evidence}”.</span>{/if}
        </li>
      {/each}
    </ul>
  {/if}

  <h4>Why it is shown</h4>
  {#if result.signals.length}
    <ul>
      {#each result.signals as signal (signal.name)}<li>{signal.label}{signal.detail ? `: ${signal.detail}` : ''}</li>{/each}
    </ul>
  {:else}
    <p class="muted">No named match signals. It matched the query and filters only.</p>
  {/if}

  <h4>About the posting</h4>
  <ul>
    <li>{result.location_label}{result.job.country ? ` (${result.job.country})` : ''}</li>
    <li>{result.posting_language_label}</li>
    {#if result.seniority.length}<li>Level: {result.seniority.join(', ')}</li>{/if}
    {#each result.language_requirements as requirement (requirement.language + requirement.strength)}
      <li>{requirement.strength === 'required' ? 'Requires' : 'Prefers'} {requirement.language}{requirement.level ? ` (${requirement.level})` : ''}</li>
    {/each}
    {#if result.job.attribution}<li>{result.job.attribution}</li>{/if}
  </ul>

  {#if result.duplicates.length}
    <h4>Also listed on</h4>
    <ul>
      {#each result.duplicates as dup (dup.source + dup.url)}
        <li>
          {#if dup.url}<a href={dup.url} target="_blank" rel="noopener noreferrer">{dup.label}<span class="vh"> (opens in a new tab)</span></a>{:else}{dup.label}{/if}
        </li>
      {/each}
    </ul>
  {/if}
</div>
