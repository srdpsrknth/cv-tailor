<script lang="ts">
  import type { CandidateStore } from '../lib/candidate.svelte';

  let { store }: { store: CandidateStore } = $props();
  const banner = $derived(store.banner);
</script>

<div role="status" class="banner-host">
  {#if banner}
    <div class={['banner', banner.kind === 'warning' && 'warn']}>
      <span>{banner.text}</span>
      <span class="banner-actions">
        {#if banner.switchBackTo}
          <button class="linkbtn" onclick={() => store.requestSwitch(banner.switchBackTo ?? null)}>Switch back</button>
        {/if}
        <button class="linkbtn" onclick={() => store.dismissBanner()}>Dismiss</button>
      </span>
    </div>
  {/if}
</div>
