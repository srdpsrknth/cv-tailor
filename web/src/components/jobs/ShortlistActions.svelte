<script lang="ts">
  import { tick } from 'svelte';
  import type { JobResultView } from '../../api/generated';
  import type { ShortlistState, ShortlistStatus } from '../../lib/shortlist.svelte';

  /**
   * Save, Mark applied and Dismiss for one posting (R18), on a result card and in the preview pane.
   * Save and Mark applied are toggles (pressing again takes the posting off the shortlist). A dismissed
   * posting collapses to one line with Restore, which undoes the dismissal (design system: Undo).
   */
  let { result, shortlist, runId, idPrefix }: {
    result: JobResultView;
    shortlist: ShortlistState;
    runId: string | null;
    idPrefix: string;
  } = $props();

  const status = $derived(shortlist.status(result));
  const busy = $derived(Boolean(shortlist.busy[result.key]));
  const error = $derived(shortlist.errors[result.key] || '');

  async function toggle(target: ShortlistStatus): Promise<void> {
    const next = status === target ? null : target;
    const done = await shortlist.set(result, next, runId);
    if (done && next === 'dismissed') {
      await tick();
      document.getElementById(`${idPrefix}-restore`)?.focus();
    }
  }

  async function restore(): Promise<void> {
    const done = shortlist.canUndo(result.key) ? await shortlist.revert(result) : await shortlist.set(result, null, runId);
    if (done) {
      await tick();
      document.getElementById(`${idPrefix}-dismiss`)?.focus();
    }
  }
</script>

{#if status === 'dismissed'}
  <div class="jobs-inline-actions jobs-dismissed-line">
    <span class="small">Dismissed. Later searches hide it.</span>
    <button type="button" class="btn quiet" id="{idPrefix}-restore" disabled={busy} onclick={restore}>
      Restore<span class="vh">: {result.job.title}</span>
    </button>
  </div>
{:else}
  <div class="jobs-inline-actions jobs-shortlist-actions" role="group" aria-label="Shortlist: {result.job.title}">
    <button type="button" class="btn" aria-pressed={status === 'saved'} disabled={busy} onclick={() => toggle('saved')}>
      {status === 'saved' ? 'Saved' : 'Save'}<span class="vh">: {result.job.title}</span>
    </button>
    <button type="button" class="btn" aria-pressed={status === 'applied'} disabled={busy} onclick={() => toggle('applied')}>
      {status === 'applied' ? 'Applied' : 'Mark applied'}<span class="vh">: {result.job.title}</span>
    </button>
    <button type="button" class="btn quiet" id="{idPrefix}-dismiss" disabled={busy} onclick={() => toggle('dismissed')}>
      Dismiss<span class="vh">: {result.job.title}</span>
    </button>
  </div>
{/if}
{#if error}<p class="err small" role="alert">{error}</p>{/if}
