<script lang="ts">
  import type { CandidateStore } from '../lib/candidate.svelte';

  let { store }: { store: CandidateStore } = $props();

  // The name and id are real text, so they wrap and are never clipped (ADR 0022).
  // The native select sits invisibly on top, so keyboard, screen-reader and touch behaviour stay native.
  const shown = $derived(store.selected);
</script>

<div class="cand" data-state={shown ? 'selected' : 'none'}>
  <span class="cand-name">{shown ? shown.name : store.loading ? 'Loading candidates' : 'Choose a candidate'}</span>
  <span class="num cand-id" id="cand-id">{shown ? shown.id : ''}</span>
  <select
    aria-label="Active candidate"
    aria-describedby="cand-id"
    value={store.selectedId ?? ''}
    disabled={store.loading || store.profiles.length === 0}
    onchange={(event) => {
      const value = event.currentTarget.value;
      store.requestSwitch(value === '' ? null : value);
      // Native select shows what the user picked until state catches up; resync if the switch was deferred.
      event.currentTarget.value = store.selectedId ?? '';
    }}
  >
    <option value="">Choose a candidate</option>
    {#each store.profiles as profile (profile.id)}
      <option value={profile.id} disabled={!profile.usable}>
        {profile.name} ({profile.id}){profile.usable ? '' : `, not usable: ${profile.unusable_reason ?? 'unknown reason'}`}
      </option>
    {/each}
  </select>
</div>
