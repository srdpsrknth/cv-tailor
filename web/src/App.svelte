<script lang="ts">
  import { onMount, setContext, tick } from 'svelte';
  import type { ApiClient, StatusLine } from './api/types';
  import { CHANGED_ELSEWHERE_EVENT } from './api/http';
  import CandidateBanner from './components/CandidateBanner.svelte';
  import CommandPalette from './components/CommandPalette.svelte';
  import Header from './components/Header.svelte';
  import ShortcutSheet from './components/ShortcutSheet.svelte';
  import StatusLineBar from './components/StatusLine.svelte';
  import SwitchGuard from './components/SwitchGuard.svelte';
  import { CandidateStore } from './lib/candidate.svelte';
  import type { Command } from './lib/palette';
  import { Router } from './lib/router.svelte';
  import { screenCommands } from './lib/commands.svelte';
  import { runSpend } from './lib/runspend.svelte';
  import { INNER_ROUTES, navCurrent, pageTitle, ROUTES } from './lib/routes';
  import { shortcuts } from './lib/shortcuts.svelte';
  import { Theme } from './lib/theme.svelte';
  import ChooseCandidate from './screens/ChooseCandidate.svelte';
  import Desk from './screens/Desk.svelte';
  import Jobs from './screens/Jobs.svelte';
  import Library from './screens/Library.svelte';
  import Workspace from './screens/Workspace.svelte';
  import NewApplication from './screens/NewApplication.svelte';
  import NotFound from './screens/NotFound.svelte';
  import Profile from './screens/Profile.svelte';
  import Settings from './screens/Settings.svelte';
  import Stub from './screens/Stub.svelte';

  let { api }: { api: ApiClient } = $props();

  // The client is chosen once at startup and never swapped while the app runs.
  // svelte-ignore state_referenced_locally
  const candidates = new CandidateStore(api);
  const router = new Router();
  const theme = new Theme();
  setContext('candidates', candidates);

  let paletteOpen = $state(false);
  let shortcutsOpen = $state(false);
  let status = $state<StatusLine | null>(null);
  let statusFor: string | null = null;
  let main: HTMLElement;

  // This run's cost comes from the screen that is running it; the rest from the server.
  const shownStatus = $derived(status && runSpend.usd !== null ? { ...status, run_cost_usd: runSpend.usd } : status);
  const route = $derived([...ROUTES, ...INNER_ROUTES].find((r) => r.id === router.current) ?? null);
  const screenName = $derived(route ? route.label : 'Page not found');

  $effect(() => {
    document.title = pageTitle(screenName, candidates.selected?.name ?? null);
  });

  // Status-line values follow the active candidate.
  $effect(() => {
    const id = candidates.selectedId;
    void runSpend.version; // a finished run asks for the month's spend again
    if (id !== statusFor) { status = null; statusFor = id; }
    if (!id) return;
    let stale = false;
    const job = router.current === 'workspace' ? router.param : null;
    api.getStatus(id, job).then((value) => { if (!stale) status = value; }, () => { if (!stale) status = null; });
    return () => { stale = true; };
  });

  const commands: Command[] = $derived([
    ...ROUTES.map((r) => ({ id: `go-${r.id}`, label: `Go to ${r.label}`, keywords: 'open screen', run: () => { location.hash = r.id; } })),
    ...candidates.usable
      .filter((p) => p.id !== candidates.selectedId)
      .map((p) => ({ id: `cand-${p.id}`, label: `Switch candidate to ${p.name}`, keywords: `${p.id} profile`, run: () => candidates.requestSwitch(p.id) })),
    { id: 'theme-system', label: 'Theme: follow system', keywords: 'appearance light dark', run: () => theme.set('system') },
    { id: 'theme-light', label: 'Theme: light', keywords: 'appearance', run: () => theme.set('light') },
    { id: 'theme-dark', label: 'Theme: dark', keywords: 'appearance night', run: () => theme.set('dark') },
    { id: 'shortcuts', label: 'Show keyboard shortcuts', keywords: 'help keys', hint: '?', run: () => { shortcutsOpen = true; } },
    // The screen on show adds its own actions: suggestion review in the workspace, Verify key in Settings.
    ...screenCommands.all,
  ]);

  async function focusHeading(): Promise<void> {
    await tick();
    main.querySelector<HTMLElement>('h1')?.focus();
  }

  function onKeydown(event: KeyboardEvent): void {
    if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      paletteOpen = !paletteOpen;
      return;
    }
    const target = event.target as HTMLElement | null;
    const typing = target?.matches('input, textarea, select, [contenteditable="true"]');
    if (event.key === '?' && shortcuts.singleKeys && !typing && !event.metaKey && !event.ctrlKey && !event.altKey && !paletteOpen) {
      event.preventDefault();
      shortcutsOpen = true;
    }
  }

  function skip(event: Event): void {
    event.preventDefault(); // A real "#main" href would be read by the hash router as a route.
    main.focus();
  }

  // S5: a save refused because the file changed on another device. Shown until the user reloads.
  let changedElsewhere = $state<string | null>(null);

  onMount(() => {
    const onChanged = (event: Event) => { changedElsewhere = String((event as CustomEvent).detail ?? ''); };
    addEventListener(CHANGED_ELSEWHERE_EVENT, onChanged);
    // Route changes move focus to the new screen's heading; the first load leaves focus alone.
    const stopRouter = router.start(() => { void focusHeading(); });
    void candidates.init();
    return () => { removeEventListener(CHANGED_ELSEWHERE_EVENT, onChanged); stopRouter(); };
  });

</script>

<svelte:window onkeydown={onKeydown} />

<a class="skip" href="#main" onclick={skip}>Skip to main content</a>
<Header current={navCurrent(router.current)} {candidates} {theme} onOpenPalette={() => (paletteOpen = true)} />

<main id="main" tabindex="-1" bind:this={main}>
  <CandidateBanner store={candidates} />
  {#if changedElsewhere}
    <div class="changed-elsewhere" role="alert">
      <span>{changedElsewhere}</span>
      <button type="button" class="btn" onclick={() => location.reload()}>Reload</button>
    </div>
  {/if}
  {#key candidates.epoch}
    {#if candidates.loading}
      <p class="muted" role="status">Loading candidates</p>
    {:else if !candidates.selected}
      <ChooseCandidate store={candidates} />
    {:else if router.current === 'desk'}
      <Desk {api} profileId={candidates.selected.id} candidateName={candidates.selected.name} />
    {:else if router.current === 'new'}
      <NewApplication {api} profileId={candidates.selected.id} />
    {:else if router.current === 'jobs'}
      <Jobs {api} profileId={candidates.selected.id} candidateName={candidates.selected.name} />
    {:else if router.current === 'library'}
      <Library {api} profileId={candidates.selected.id} candidateName={candidates.selected.name} />
    {:else if router.current === 'workspace' && router.param}
      {#key router.param}
        <Workspace {api} profileId={candidates.selected.id} jobId={router.param} />
      {/key}
    {:else if router.current === 'profile'}
      <Profile {api} profileId={candidates.selected.id} candidateName={candidates.selected.name} />
    {:else if router.current === 'settings'}
      <Settings {api} {theme} />
    {:else}
      <NotFound />
    {/if}
  {/key}
</main>

<StatusLineBar stage={screenName} status={shownStatus} onShowShortcuts={() => (shortcutsOpen = true)} />
<CommandPalette bind:open={paletteOpen} {commands} />
<ShortcutSheet bind:open={shortcutsOpen} />
<SwitchGuard store={candidates} />

<style>
  .changed-elsewhere { display: flex; gap: 12px; align-items: center; border-left: 3px solid var(--warn); background: var(--warn-wash); padding: 8px 12px; margin-bottom: 12px; }
</style>
