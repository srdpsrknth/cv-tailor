<script lang="ts">
  import type { SyncConflict, SyncConflictResolved } from '../../api/generated';
  import { tick } from 'svelte';
  import { baseName, choiceFor, conflictLine, keepLabel, resolvedLine, timeLabel, type ConflictChoice } from '../../lib/conflicts';

  /**
   * "Sync conflict" notice (F4): a file was changed on two devices before they synced, and the sync tool
   * kept both. The candidate keeps one; the server moves the other into a `conflicts/` folder beside it.
   * Nothing is deleted. Used by the workspace (application files) and the Profile (profile.yaml).
   */
  let {
    conflicts,
    resolve,
    onresolved,
    blocked = null,
  }: {
    conflicts: SyncConflict[];
    resolve: (choice: ConflictChoice) => Promise<SyncConflictResolved>;
    onresolved?: (result: SyncConflictResolved, choice: ConflictChoice) => void;
    /** Why choosing is not possible right now (for example unsaved edits), or null. */
    blocked?: string | null;
  } = $props();

  let busy = $state<string | null>(null);
  let error = $state<string | null>(null);
  let done = $state<string | null>(null);
  let errorBox: HTMLElement | undefined = $state();
  let doneBox: HTMLElement | undefined = $state();

  async function choose(c: SyncConflict, keep: 'file' | 'copy'): Promise<void> {
    const choice: ConflictChoice = choiceFor(c, keep);
    busy = c.copy_file;
    error = null;
    done = null;
    try {
      const result = await resolve(choice);
      done = resolvedLine(choice, result);
      onresolved?.(result, choice);
    } catch (e) {
      error = e instanceof Error ? e.message : 'The choice could not be saved. Nothing was moved.';
    } finally {
      busy = null;
    }
    // The pressed button is gone (or disabled): keep focus on what just happened, never on the page body.
    await tick();
    (error ? errorBox : doneBox)?.focus();
  }
</script>

{#if conflicts.length > 0}
  <div class="banner warn sync" role="region" aria-labelledby="sync-title" data-testid="sync-conflicts">
    <div class="sync-body">
      <h2 id="sync-title">Sync conflict</h2>
      <p class="d">These files were changed on two devices before they synced, so both versions were kept. Choose one; the other is moved to a <span class="num">conflicts</span> folder beside it, never deleted.</p>
      {#if blocked}<p class="d"><b>{blocked}</b></p>{/if}
      <ul>
        {#each conflicts as c (c.copy_file)}
          <li data-file={c.file}>
            <span>{conflictLine(c)}</span>
            <span class="banner-actions">
              <button type="button" class="btn" disabled={busy !== null || blocked !== null} onclick={() => choose(c, 'file')}
                      aria-label={`${keepLabel(c, 'file')} of ${baseName(c.file)}, changed ${timeLabel(c.file_modified)}`}>{keepLabel(c, 'file')}</button>
              <button type="button" class="btn" disabled={busy !== null || blocked !== null} onclick={() => choose(c, 'copy')}
                      aria-label={`${keepLabel(c, 'copy')}, changed ${timeLabel(c.copy_modified)}`}>{keepLabel(c, 'copy')}</button>
            </span>
          </li>
        {/each}
      </ul>
    </div>
  </div>
{/if}
{#if error}<div class="banner bad" role="alert" tabindex="-1" bind:this={errorBox}><span>{error}</span></div>{/if}
{#if done}<div class="banner" role="status" tabindex="-1" bind:this={doneBox} data-testid="sync-resolved"><span>{done}</span><button class="linkbtn" onclick={() => (done = null)}>Dismiss</button></div>{/if}

<style>
  .sync-body { min-width: 0; flex: 1 1 auto }
  .sync h2 { margin: 0 0 4px }
  .sync .d { margin: 0 0 8px; color: var(--ink) }
  .sync ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px }
  .sync li { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; justify-content: space-between; overflow-wrap: anywhere }
  .sync .banner-actions { flex-wrap: wrap; gap: 8px }
</style>
