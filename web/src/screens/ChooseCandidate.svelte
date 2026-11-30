<script lang="ts">
  import type { CandidateStore } from '../lib/candidate.svelte';
  import Placeholder from '../components/Placeholder.svelte';

  let { store }: { store: CandidateStore } = $props();
</script>

<Placeholder title="Choose a candidate">
  {#if store.loadError}
    <p class="banner bad" role="alert">The profile list could not be loaded. {store.loadError} Reload the page to try again.</p>
  {:else if store.usable.length === 0}
    <p class="muted lead">No usable profile was found in the store, so there is nothing to work on yet.</p>
    {#if store.profiles.length}
      <ul class="reasons">
        {#each store.profiles as profile (profile.id)}
          <li><b>{profile.name}</b> <span class="num">{profile.id}</span>: {profile.unusable_reason ?? 'not usable'}</li>
        {/each}
      </ul>
    {/if}
  {:else}
    <p class="muted lead">Several profiles are available and none was remembered, so pick the candidate you are working for. Nothing is chosen for you.</p>
    <ul class="choices">
      {#each store.usable as profile (profile.id)}
        <li><button class="btn" onclick={() => store.requestSwitch(profile.id)}>{profile.name} <span class="num">{profile.id}</span></button></li>
      {/each}
    </ul>
  {/if}
</Placeholder>
