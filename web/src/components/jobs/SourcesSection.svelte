<script lang="ts">
  import type { SourcesResponse } from '../../api/generated';

  let { sources, error }: { sources: SourcesResponse | null; error: string | null } = $props();
</script>

<section class="jobs-sources" aria-labelledby="jobs-sources-h">
  <h2 id="jobs-sources-h">Sources</h2>
  {#if error}
    <p class="muted">The source list could not be loaded. {error}</p>
  {:else if !sources}
    <p class="muted" role="status">Loading sources</p>
  {:else}
    <p class="muted">Today's search reads the sources below. Choosing your own employers and boards for each candidate is coming; until then this list is fixed.</p>
    <ul class="jobs-source-list">
      {#each sources.sources as source (source.name)}
        <li>
          <b>{source.label}</b>
          {#if source.is_sample}<span class="tag sample">Sample board</span>{/if}
          <span class="muted"> {source.description}</span>
        </li>
      {/each}
    </ul>
  {/if}
</section>
