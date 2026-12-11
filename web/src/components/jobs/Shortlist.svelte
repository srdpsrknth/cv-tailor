<script lang="ts">
  import { tick, untrack } from 'svelte';
  import type { ShortlistEntry, ShortlistView } from '../../api/generated';
  import type { JobsApi } from '../../api/types';
  import { dayLabel, tone } from '../../lib/jobs';
  import { STATUS_DONE, type ShortlistState, type ShortlistStatus } from '../../lib/shortlist.svelte';

  /**
   * The candidate's shortlist (WP5, R18): saved, applied and dismissed postings with what the last full
   * reads of their boards say (R17: still listed, no longer listed, or not confirmed). Filter by status,
   * change a status, or remove a posting with Undo. A dismissed posting can be restored here.
   */
  let { api, profileId, shortlist }: { api: JobsApi; profileId: string; shortlist: ShortlistState } = $props();

  type Filter = 'all' | ShortlistStatus;
  const FILTERS: { id: Filter; label: string }[] = [
    { id: 'all', label: 'All' }, { id: 'saved', label: 'Saved' }, { id: 'applied', label: 'Applied' }, { id: 'dismissed', label: 'Dismissed' },
  ];

  let view = $state<ShortlistView | null>(null);
  let loadError = $state<string | null>(null);
  let filter = $state<Filter>('all');
  let busy = $state<string | null>(null);
  let rowError = $state<{ key: string; message: string } | null>(null);
  /** The last removal, kept so it can be undone. */
  let removed = $state<{ title: string; key: string; entry: Record<string, unknown> | null } | null>(null);
  let message = $state('');

  async function load(): Promise<void> {
    try {
      view = await api.getShortlist(profileId);
      loadError = null;
    } catch (e) {
      loadError = e instanceof Error ? e.message : 'The shortlist could not be loaded.';
    }
  }

  // Reload whenever a result card changes the shortlist.
  $effect(() => {
    void shortlist.version;
    untrack(() => { void load(); });
  });

  const counts = $derived(view?.counts ?? { saved: 0, applied: 0, dismissed: 0 });
  const total = $derived(counts.saved + counts.applied + counts.dismissed);
  const rows = $derived((view?.entries ?? []).filter((e) => filter === 'all' || e.status === filter));

  function title(entry: ShortlistEntry): string {
    return entry.posting.title || entry.key;
  }

  async function change(entry: ShortlistEntry, status: ShortlistStatus | null): Promise<void> {
    busy = entry.key;
    rowError = null;
    try {
      const answer = await api.changeShortlist(profileId, { key: entry.key, status });
      if (status === null) {
        removed = { title: title(entry), key: answer.key, entry: answer.previous ?? null };
        message = `Removed from the shortlist: ${title(entry)}.`;
      } else {
        message = `${STATUS_DONE[status]}: ${title(entry)}.`;
      }
      shortlist.counts = answer.counts;
      await load();
      // The row moves (newest change first) or leaves the filter, so focus goes to a stable place.
      await tick();
      document.getElementById(status === null ? 'jobs-shortlist-undo' : 'jobs-shortlist-h')?.focus();
    } catch (e) {
      rowError = { key: entry.key, message: e instanceof Error ? e.message : 'The shortlist could not be changed.' };
    } finally {
      busy = null;
    }
  }

  async function undoRemove(): Promise<void> {
    if (!removed) return;
    const undo = removed;
    try {
      await api.restoreShortlist(profileId, { key: undo.key, entry: undo.entry });
      removed = null;
      message = `Back on the shortlist: ${undo.title}.`;
      await load();
      await tick();
      document.getElementById('jobs-shortlist-h')?.focus();
    } catch (e) {
      rowError = { key: undo.key, message: e instanceof Error ? e.message : 'The removal could not be undone.' };
    }
  }

  function meta(entry: ShortlistEntry): string {
    return [entry.posting.company, entry.posting.location, entry.posting.source_label].filter(Boolean).join(' · ');
  }

  function changed(entry: ShortlistEntry): string {
    const day = dayLabel(entry.updated_at);
    const what = entry.status === 'applied' && entry.application_id ? `Applied (application ${entry.application_id})` : entry.status_label;
    return day ? `${what} on ${day}` : what;
  }
</script>

<section class="jobs-shortlist" aria-labelledby="jobs-shortlist-h" data-testid="shortlist">
  <div class="jobs-section-head">
    <h2 id="jobs-shortlist-h" tabindex="-1">Shortlist <span class="muted small">{total ? `${total} ${total === 1 ? 'posting' : 'postings'}` : ''}</span></h2>
  </div>
  <p class="vh" role="status" aria-live="polite">{message}</p>

  {#if loadError}
    <p class="muted">The shortlist could not be loaded. {loadError} <button class="linkbtn" onclick={load}>Try again</button></p>
  {:else if !view}
    <p class="muted" role="status">Loading the shortlist</p>
  {:else}
    <div class="jobs-inline-actions jobs-filter" role="group" aria-label="Show on the shortlist">
      {#each FILTERS as f (f.id)}
        <button type="button" class="btn quiet" aria-pressed={filter === f.id} onclick={() => (filter = f.id)}>
          {f.label} <span class="count">{f.id === 'all' ? total : counts[f.id]}</span>
        </button>
      {/each}
    </div>

    {#if removed}
      <div class="banner" role="note">
        <span>Removed “{removed.title}” from the shortlist.</span>
        <button type="button" class="linkbtn" id="jobs-shortlist-undo" onclick={undoRemove}>Undo</button>
      </div>
    {/if}

    {#if !total}
      <p class="muted">Nothing yet. Save a result to keep it here, mark it applied once you have applied, or dismiss it to hide it from later searches.</p>
    {:else if !rows.length}
      <p class="muted">No {filter} postings.</p>
    {:else}
      <ul class="jobs-shortlist-list">
        {#each rows as entry (entry.key)}
          <li class="jobs-shortlist-row">
            <div class="jobs-saved-text">
              <b>
                {#if entry.posting.url}
                  <a href={entry.posting.url} target="_blank" rel="noopener noreferrer">{title(entry)}<span class="vh"> (opens the posting in a new tab)</span></a>
                {:else}{title(entry)}{/if}
              </b>
              {#if meta(entry)}<span class="muted small">{meta(entry)}</span>{/if}
              <span class="jobs-tags">
                <span class="small">{changed(entry)}</span>
                <span class="chip {tone(entry.freshness.tone)}">{entry.freshness.label}{entry.freshness.state === 'expired' && dayLabel(entry.freshness.expired_at) ? ` since ${dayLabel(entry.freshness.expired_at)}` : ''}</span>
              </span>
            </div>
            <div class="jobs-inline-actions" role="group" aria-label="Change {title(entry)}">
              {#if entry.status !== 'saved'}
                <button type="button" class="btn" disabled={busy === entry.key} onclick={() => change(entry, 'saved')}>{entry.status === 'dismissed' ? 'Restore and save' : 'Move to saved'}<span class="vh">: {title(entry)}</span></button>
              {/if}
              {#if entry.status !== 'applied'}
                <button type="button" class="btn" disabled={busy === entry.key} onclick={() => change(entry, 'applied')}>Mark applied<span class="vh">: {title(entry)}</span></button>
              {/if}
              {#if entry.status !== 'dismissed'}
                <button type="button" class="btn quiet" disabled={busy === entry.key} onclick={() => change(entry, 'dismissed')}>Dismiss<span class="vh">: {title(entry)}</span></button>
              {/if}
              <button type="button" class="btn quiet" disabled={busy === entry.key} onclick={() => change(entry, null)}>Remove<span class="vh">: {title(entry)}</span></button>
            </div>
            {#if rowError?.key === entry.key}<p class="err small" role="alert">{rowError.message}</p>{/if}
          </li>
        {/each}
      </ul>
    {/if}
  {/if}
</section>
