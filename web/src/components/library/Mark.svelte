<script lang="ts">
  /**
   * A small status shape. Shape and the visible text beside it carry the meaning, never colour alone
   * (circle: fine, triangle: needs a look, square: failed, ring: not applicable, dash: not available).
   */
  type Shape = 'circle' | 'triangle' | 'square' | 'ring' | 'dash';
  let { shape, tone = 'ink' }: { shape: Shape; tone?: 'ok' | 'warn' | 'bad' | 'ink' | 'signal' | 'muted' } = $props();
</script>

<svg class="shape" data-tone={tone} width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" focusable="false">
  {#if shape === 'circle'}
    <circle cx="5" cy="5" r="4" fill="currentColor" />
  {:else if shape === 'triangle'}
    <path d="M5 1 9.5 9H.5z" fill="currentColor" />
  {:else if shape === 'square'}
    <rect x="1" y="1" width="8" height="8" fill="currentColor" />
  {:else if shape === 'ring'}
    <rect x="1.75" y="1.75" width="6.5" height="6.5" fill="none" stroke="currentColor" stroke-width="1.5" />
  {:else}
    <path d="M1 5h8" stroke="currentColor" stroke-width="1.5" />
  {/if}
</svg>

<style>
  .shape { flex: none; color: var(--ink) }
  .shape[data-tone='ok'] { color: var(--ok) }
  .shape[data-tone='warn'] { color: var(--warn) }
  .shape[data-tone='bad'] { color: var(--bad) }
  .shape[data-tone='signal'] { color: var(--signal) }
  .shape[data-tone='muted'] { color: var(--muted) }
</style>
