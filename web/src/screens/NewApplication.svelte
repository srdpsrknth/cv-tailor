<script lang="ts">
  import { getContext, onMount } from 'svelte';
  import type { CandidateStore } from '../lib/candidate.svelte';
  import Placeholder from '../components/Placeholder.svelte';

  const candidates = getContext<CandidateStore>('candidates');
  let posting = $state('');

  // Stand-in for the real draft state: unsaved text makes a candidate switch ask first (ADR 0022).
  onMount(() => candidates.registerDirtyCheck(() => posting.trim() !== ''));
</script>

<Placeholder title="New application">
  <p class="muted lead">Paste a posting, check what was read from it, then start a draft. Nothing is sent until you confirm.</p>
  <div class="f">
    <label for="posting">Job posting</label>
    <textarea id="posting" rows="6" bind:value={posting} placeholder="Paste the posting text"></textarea>
  </div>
  <p class="muted note">Placeholder screen: the paste, parse, estimate and paid-confirm flow is built in WP6.</p>
</Placeholder>
