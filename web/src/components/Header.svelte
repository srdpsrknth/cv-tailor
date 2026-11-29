<script lang="ts">
  import { onMount } from 'svelte';
  import type { CandidateStore } from '../lib/candidate.svelte';
  import type { Theme } from '../lib/theme.svelte';
  import { shouldStack } from '../lib/fit';
  import { paletteKeyLabel } from '../lib/platform';
  import { ROUTES } from '../lib/routes';
  import CandidateSwitcher from './CandidateSwitcher.svelte';

  let {
    current,
    candidates,
    theme,
    onOpenPalette,
  }: { current: string | null; candidates: CandidateStore; theme: Theme; onOpenPalette: () => void } = $props();

  let header: HTMLElement;
  let nav: HTMLElement;
  let right: HTMLElement;
  const keyLabel = paletteKeyLabel();

  /**
   * Measure whether the nav fits beside the candidate switcher. If not, give it its own
   * full-width row (class "stacked"). Links are never hidden or scrolled away.
   * The right-hand group counts too: a nav that just fits can squeeze the switcher and the
   * buttons until they spill past the edge and scroll the page sideways.
   * The class is managed here, not by Svelte, because the measurement needs a clean slate.
   */
  function fit(): void {
    header.classList.remove('stacked');
    const over = shouldStack(nav.scrollWidth, nav.clientWidth) || shouldStack(right.scrollWidth, right.clientWidth);
    header.classList.toggle('stacked', over);
    const pinned = getComputedStyle(header).position === 'sticky';
    document.documentElement.style.setProperty('--top-h', `${pinned ? header.offsetHeight : 0}px`);
  }

  onMount(() => {
    let frame = 0;
    const queue = () => {
      if (!frame) frame = requestAnimationFrame(() => { frame = 0; fit(); });
    };
    fit();
    addEventListener('resize', queue);
    // The switcher's width follows the candidate name, so remeasure when it changes.
    const observer = new ResizeObserver(queue);
    observer.observe(header.querySelector('.cand')!);
    void document.fonts?.ready.then(queue);
    return () => {
      removeEventListener('resize', queue);
      observer.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  });
</script>

<header class="top" bind:this={header}>
  <a class="mark" href="#desk" aria-label="CV Tailor, Desk">
    <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M10 1.5v4M10 14.5v4M1.5 10h4M14.5 10h4" stroke="currentColor" stroke-width="1.5"/></svg>
    <span class="mark-text">CV Tailor</span>
  </a>
  <nav class="main" aria-label="Main" bind:this={nav}>
    {#each ROUTES as route (route.id)}
      <a
        href={`#${route.id}`}
        aria-current={current === route.id ? 'page' : undefined}
        aria-label={route.short ? route.label : undefined}
        title={route.short ? route.label : undefined}
      >{#if route.short}{route.short}<span class="nav-long">{route.label.slice(route.short.length)}</span>{:else}{route.label}{/if}</a>
    {/each}
  </nav>
  <div class="right" bind:this={right}>
    <CandidateSwitcher store={candidates} />
    <button class="btn quiet" id="open-pal" aria-label={`Command palette, ${keyLabel}`} title="Command palette" onclick={onOpenPalette}>
      <kbd>{keyLabel}</kbd>
    </button>
    <button class="btn quiet" id="theme" aria-label={`Theme: ${theme.label}`} title="Switch theme (system, light, dark)" onclick={() => theme.cycle()}>
      <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M8 1.5a6.5 6.5 0 0 1 0 13z" fill="currentColor"/></svg>
      <span id="theme-label">{theme.label}</span>
    </button>
  </div>
</header>
