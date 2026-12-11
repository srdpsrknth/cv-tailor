<script lang="ts">
  import { tick, untrack } from 'svelte';
  import type { SavedSearchView, SavedSearchesView } from '../../api/generated';
  import { ApiError } from '../../api/http';
  import type { JobsApi } from '../../api/types';
  import { lastRunLabel, problemFor, savedSummary, toSaved, type FormValues } from '../../lib/jobs';

  /** Saved searches (R15): run one, save the form as a new one, delete one (with a confirm step). */
  let {
    api,
    profileId,
    current,
    busy,
    sourcesRevision,
    onrun,
    reloadOn = null,
  }: {
    api: JobsApi;
    profileId: string;
    current: FormValues;
    busy: boolean;
    /** The board list's revision: a change (a board added or removed) reloads which boards each search misses. */
    sourcesRevision: string | null | undefined;
    onrun: (search: SavedSearchView) => void;
    /** WP5: changes when a search finishes, so each saved search shows its last run (R30). */
    reloadOn?: string | null;
  } = $props();

  let view = $state<SavedSearchesView | null>(null);
  let loadError = $state<string | null>(null);
  let naming = $state(false);
  let name = $state('');
  let nameError = $state<string | null>(null);
  let saving = $state(false);
  let confirming = $state<string | null>(null);
  let message = $state('');
  let actionError = $state<string | null>(null);
  let nameInput: HTMLInputElement | undefined = $state();
  let saveButton: HTMLButtonElement | undefined = $state();

  async function load(): Promise<void> {
    try {
      view = await api.listSavedSearches(profileId);
      loadError = null;
    } catch (e) {
      loadError = e instanceof Error ? e.message : 'The saved searches could not be loaded.';
    }
  }

  $effect(() => {
    void sourcesRevision;
    void reloadOn;
    untrack(() => { void load(); });
  });

  async function startNaming(): Promise<void> {
    naming = true;
    nameError = null;
    await tick();
    nameInput?.focus();
  }

  async function cancelNaming(): Promise<void> {
    naming = false;
    name = '';
    nameError = null;
    await tick();
    saveButton?.focus();
  }

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!name.trim()) {
      nameError = 'Give the search a name.';
      nameInput?.focus();
      return;
    }
    saving = true;
    try {
      view = await api.createSavedSearch(profileId, toSaved(name, current, view?.revision ?? null));
      message = `Saved “${name.trim()}”.`;
      naming = false;
      name = '';
      nameError = null;
      await tick();
      saveButton?.focus();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        nameError = 'The saved searches changed in another window. They are reloaded; save again.';
        await load();
      } else {
        nameError = (e instanceof ApiError && problemFor(e.problems, 'name')) || (e instanceof Error ? e.message : 'The search could not be saved.');
      }
      nameInput?.focus();
    } finally {
      saving = false;
    }
  }

  async function remove(search: SavedSearchView): Promise<void> {
    actionError = null;
    try {
      view = await api.deleteSavedSearch(profileId, search.id, view?.revision ?? null);
      confirming = null;
      message = `Deleted “${search.name}”.`;
      await tick();
      saveButton?.focus();
    } catch (e) {
      actionError = e instanceof Error ? e.message : 'The search could not be deleted.';
      if (e instanceof ApiError && e.status === 409) await load();
    }
  }

  /** The confirm step takes focus as a group, never on its action button (design system). */
  const focusSelf = (el: HTMLElement) => { el.focus(); };

  function keydown(event: KeyboardEvent): void {
    if (event.key === 'Escape' && naming) void cancelNaming();
  }
</script>

<section class="jobs-saved" aria-labelledby="jobs-saved-h">
  <div class="jobs-section-head">
    <h2 id="jobs-saved-h">Saved searches</h2>
    {#if !naming}
      <button type="button" class="btn" bind:this={saveButton} onclick={startNaming}>Save this search</button>
    {/if}
  </div>
  <p class="vh" role="status" aria-live="polite">{message}</p>

  {#if naming}
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <form class="jobs-save-form" onsubmit={save} onkeydown={keydown} novalidate>
      <div class="f">
        <label for="jobs-save-name">Name for this search</label>
        <input id="jobs-save-name" type="text" bind:this={nameInput} bind:value={name} maxlength="120" autocomplete="off"
          aria-invalid={nameError ? 'true' : undefined} aria-describedby={nameError ? 'jobs-save-err' : 'jobs-save-help'} />
        {#if nameError}<p id="jobs-save-err" class="err">{nameError}</p>{:else}<p id="jobs-save-help" class="muted small">Saves the query and filters as they are in the form now.</p>{/if}
      </div>
      <div class="jobs-inline-actions">
        <button type="submit" class="btn primary" disabled={saving}>{saving ? 'Saving' : 'Save search'}</button>
        <button type="button" class="btn quiet" onclick={cancelNaming}>Cancel</button>
      </div>
    </form>
  {/if}

  {#if loadError}
    <p class="muted">The saved searches could not be loaded. {loadError} <button class="linkbtn" onclick={load}>Try again</button></p>
  {:else if !view}
    <p class="muted" role="status">Loading saved searches</p>
  {:else if !view.searches.length}
    <p class="muted">None yet. Set the query and filters, then save them to run them again with one click.</p>
  {:else}
    {#if actionError}<p class="err" role="alert">{actionError}</p>{/if}
    <ul class="jobs-saved-list">
      {#each view.searches as search (search.id)}
        <li>
          <div class="jobs-saved-text">
            <b>{search.name}</b>
            <span class="muted small">{savedSummary(search)}</span>
            <span class="small" class:jobs-saved-new={Boolean(search.last_run?.new)} data-testid="saved-last-run">{lastRunLabel(search.last_run)}</span>
            {#if search.missing_source_ids.length}
              <span class="err small">Uses boards that are no longer in the list: {search.missing_source_ids.join(', ')}</span>
            {/if}
          </div>
          {#if confirming === search.id}
            <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
            <div class="jobs-inline-actions jobs-confirm" role="group" aria-label="Delete {search.name}?" tabindex="-1" {@attach focusSelf}
              onkeydown={(e) => { if (e.key === 'Escape') confirming = null; }}>
              <span class="small">Delete “{search.name}”?</span>
              <button type="button" class="btn" onclick={() => remove(search)}>Delete search</button>
              <button type="button" class="btn quiet" onclick={() => (confirming = null)}>Keep it</button>
            </div>
          {:else}
            <div class="jobs-inline-actions">
              <button type="button" class="btn" disabled={busy || search.missing_source_ids.length > 0} onclick={() => onrun(search)}>Run<span class="vh"> {search.name}</span></button>
              <button type="button" class="btn quiet" onclick={() => (confirming = search.id)}>Delete<span class="vh"> {search.name}</span></button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>
