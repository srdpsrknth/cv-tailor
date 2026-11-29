<script lang="ts">
  import { getContext } from 'svelte';
  import type { CandidateStore } from '../lib/candidate.svelte';
  import Placeholder from '../components/Placeholder.svelte';

  let { title, lead, wp }: { title: string; lead: string; wp: number } = $props();
  const candidates = getContext<CandidateStore>('candidates');
</script>

<Placeholder {title}>
  <p class="muted lead">{lead}</p>
  {#if candidates.selected}
    <p>Candidate: <b>{candidates.selected.name}</b> <span class="num">{candidates.selected.id}</span></p>
  {/if}
  <p class="muted note">Placeholder screen: built in WP{wp}.</p>
</Placeholder>
