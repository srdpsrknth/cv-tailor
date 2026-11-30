<script lang="ts">
  import { tick } from 'svelte';
  import { bannerText, letterChanged, originalBannerText, versionName, type BannerMode } from '../../lib/revisions';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';

  /**
   * One line above the document saying which saved version is on screen and which version it was built
   * on, with a way to switch. The latest version is edited in place; an older one, or the original draft,
   * is read-only, and can be restored or used to start a new revision from. On the cover letter it speaks
   * only when the letter differs between the original and the version shown; a CV-only revision leaves the
   * letter as it was.
   */
  let { store, subject = 'cv' }: { store: WorkspaceStore; subject?: 'cv' | 'letter' } = $props();

  const entry = $derived(store.shownEntry);
  const timeline = $derived(store.timeline);
  const differs = $derived(subject === 'cv' || letterChanged(store.detail?.content, store.viewContent));
  const mode = $derived<BannerMode>(store.editable ? (store.branchFrom !== null ? 'branch' : 'latest') : 'older');
  /** The version the next save is built on, when it is not the one on show. */
  const branchEntry = $derived(store.branchFrom && store.branchFrom !== 'original' ? timeline.find((r) => r.id === store.branchFrom) ?? null : null);
  const pending = $derived(store.pending);
  const pendingText = $derived.by(() => {
    const n = store.edit.count;
    const edits = `${n} unsaved ${n === 1 ? 'edit' : 'edits'}`;
    if (pending?.kind === 'restore') return `Restoring saves a copy as the new latest version and drops your ${edits}.`;
    if (pending?.kind === 'latest') return `Going back to the latest version drops your ${edits}.`;
    return `Starting a revision from another version drops your ${edits}.`;
  });
  let confirmButton = $state<HTMLButtonElement | undefined>();
  $effect(() => {
    if (pending) void tick().then(() => confirmButton?.focus());
  });
</script>

{#if pending && subject === 'cv'}
  <div class="banner warn" role="alert" data-revision-confirm>
    <span class="confirm-edits">
      <span>{pendingText}</span>
      <button class="btn primary" bind:this={confirmButton} data-act="confirm-discard" onclick={() => store.confirmPending()}>Discard edits and continue</button>
      <button class="btn" data-act="keep-editing" onclick={() => store.cancelPending()}>Keep editing</button>
    </span>
  </div>
{/if}

{#if store.revisionError}
  <div class="banner warn" role="status" data-revision-banner="error">
    <span>{store.revisionError} The original draft is shown.</span>
    <span class="banner-actions"><button class="linkbtn" data-act="retry-revision" onclick={() => store.ensureContent()}>Try again</button></span>
  </div>
{:else if entry && store.showingRevision && differs}
  <div class="banner" data-revision-banner="revision" data-mode={mode}>
    <span>{bannerText(timeline, entry, subject, mode)}{#if mode === 'older' && branchEntry && subject === 'cv'}{' '}Your next version is still built on {versionName(branchEntry).toLowerCase()}.{/if}</span>
    <span class="banner-actions">
      {#if mode === 'older' && subject === 'cv' && store.canRerender}
        <button class="linkbtn" data-act="start-from" onclick={() => store.request('start', entry.id)}>Start a revision from this version</button>
        <button class="linkbtn" data-act="restore" disabled={store.restoring !== null} onclick={() => store.request('restore', entry.id)}>{store.restoring === entry.id ? 'Restoring' : 'Restore'}</button>
      {/if}
      {#if mode === 'branch' || store.branchFrom !== null}
        <button class="linkbtn" data-act="back-to-latest" onclick={() => store.request('latest', '')}>Back to the latest version</button>
      {:else if mode === 'older'}
        <button class="linkbtn" data-act="show-latest" onclick={() => store.select('auto')}>Show the latest version</button>
      {/if}
      <button class="linkbtn" data-act="show-original" onclick={() => store.select('original')}>Show the original draft</button>
    </span>
  </div>
{:else if timeline.length > 0 && store.choice === 'original'}
  <div class="banner" data-revision-banner="original" data-mode={store.editable ? 'branch' : 'older'}>
    <span>{originalBannerText(timeline, store.editable)}</span>
    <span class="banner-actions">
      {#if store.editable}
        <button class="linkbtn" data-act="back-to-latest" onclick={() => store.request('latest', '')}>Back to the latest version</button>
      {:else}
        {#if subject === 'cv' && store.canRerender}
          <button class="linkbtn" data-act="start-from" onclick={() => store.request('start', 'original')}>Start a revision from this version</button>
          <button class="linkbtn" data-act="restore" disabled={store.restoring !== null} onclick={() => store.request('restore', 'original')}>{store.restoring === 'original' ? 'Restoring' : 'Restore'}</button>
        {/if}
        <button class="linkbtn" data-act="show-latest" onclick={() => (store.branchFrom !== null ? store.request('latest', '') : store.select('auto'))}>{store.branchFrom !== null ? 'Back to the latest version' : 'Show the latest version'}</button>
      {/if}
    </span>
  </div>
{/if}
