<script lang="ts">
  import { onMount, tick } from 'svelte';
  import type { ConfiguredSource, JobSourcesView, SourceFamily, SourceImportPreview } from '../../api/generated';
  import { ApiError } from '../../api/http';
  import type { JobsApi } from '../../api/types';
  import { problemFor, tone } from '../../lib/jobs';
  import CatalogueBrowser from './CatalogueBrowser.svelte';

  /**
   * The candidate's job boards (R1): add one by family and name, remove, switch off, import a pasted
   * board list, and see every family's policy status. Validation and policy come from the server.
   */
  let {
    api,
    profileId,
    candidateName,
    onchange,
  }: { api: JobsApi; profileId: string; candidateName: string; onchange: (view: JobSourcesView) => void } = $props();

  let view = $state<JobSourcesView | null>(null);
  let loadError = $state<string | null>(null);
  let message = $state('');
  let listError = $state<string | null>(null);
  let confirming = $state<string | null>(null);
  let pending = $state<string | null>(null);

  // Add form
  let family = $state('');
  let identifier = $state('');
  let company = $state('');
  let region = $state('');
  let careersUrl = $state('');
  let problems = $state<{ path: string; message: string }[]>([]);
  let addError = $state<string | null>(null);
  let adding = $state(false);

  // Import
  let importText = $state('');
  let preview = $state<SourceImportPreview | null>(null);
  let importError = $state<string | null>(null);
  let importing = $state(false);

  let familySelect: HTMLSelectElement | undefined = $state();
  let addHeading: HTMLElement | undefined = $state();
  let catalogue: CatalogueBrowser | undefined = $state();

  const addable = $derived(view?.families.filter((f) => f.addable) ?? []);
  const unavailable = $derived(view?.families.filter((f) => !f.addable) ?? []);
  const chosen = $derived<SourceFamily | undefined>(view?.families.find((f) => f.family === family));

  async function load(): Promise<void> {
    try {
      set(await api.listJobSources(profileId));
      loadError = null;
    } catch (e) {
      loadError = e instanceof Error ? e.message : 'The board list could not be loaded.';
    }
  }

  function set(next: JobSourcesView): void {
    view = next;
    onchange(next);
    catalogue?.refresh();
    if (!family || !next.families.some((f) => f.family === family && f.addable)) family = next.families.find((f) => f.addable)?.family ?? '';
  }

  onMount(() => { void load(); });

  /** Move focus to the add form (the empty state's call to action). */
  export async function focusAdd(): Promise<void> {
    await tick();
    familySelect?.focus();
  }

  /** Reload the list, e.g. after a search updated each board's health. */
  export function reload(): void {
    void load();
  }

  /** Open the starter catalogue on one domain and market (a coverage gap's call to action). */
  export async function showCatalogue(domain: string, market: string): Promise<void> {
    await catalogue?.show(domain, market);
  }

  function added(next: JobSourcesView, text: string): void {
    set(next);
    message = text;
  }

  export async function focusImport(): Promise<void> {
    await tick();
    document.getElementById('jobs-import-text')?.focus();
  }

  async function stale(error: unknown): Promise<boolean> {
    if (error instanceof ApiError && error.status === 409) {
      await load();
      return true;
    }
    return false;
  }

  async function add(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!view || !chosen) return;
    adding = true;
    problems = [];
    addError = null;
    const spec = {
      family,
      identifier: chosen.identifier ? identifier : null,
      company: company || null,
      region: chosen.regions.length ? region || null : null,
      careers_url: chosen.needs_careers_url ? careersUrl : null,
    };
    try {
      set(await api.addJobSource(profileId, spec, view.revision ?? null));
      message = `Added ${company || identifier || chosen.name}.`;
      identifier = '';
      company = '';
      careersUrl = '';
    } catch (e) {
      if (await stale(e)) {
        addError = 'The board list changed in another window. It is reloaded; add the board again.';
      } else if (e instanceof ApiError && e.problems.length) {
        problems = e.problems;
        addError = problems.some((p) => p.path) ? null : e.message;
      } else {
        addError = e instanceof Error ? e.message : 'The board could not be added.';
      }
      await tick();
      const first = problems.find((p) => p.path)?.path;
      document.getElementById(first ? `jobs-add-${first}` : 'jobs-add-family')?.focus();
    } finally {
      adding = false;
    }
  }

  async function toggle(source: ConfiguredSource, box: HTMLInputElement): Promise<void> {
    if (!view) return;
    const enabled = box.checked;
    pending = source.source_id;
    listError = null;
    try {
      set(await api.setJobSourceEnabled(profileId, source.source_id, enabled, view.revision ?? null));
      message = `${source.label} ${enabled ? 'will be searched' : 'is switched off'}.`;
    } catch (e) {
      // The box shows what is saved, not the click that failed. A reloaded list may leave
      // `source.enabled` unchanged, so Svelte would not rewrite the box: set it here.
      box.checked = source.enabled;
      listError = (await stale(e))
        ? 'The board list changed in another window. It is reloaded; try again.'
        : `${source.label} could not be ${enabled ? 'switched on' : 'switched off'}. ${e instanceof Error ? e.message : ''}`.trim();
      const saved = view?.sources.find((s) => s.source_id === source.source_id);
      if (saved) box.checked = saved.enabled;
    } finally {
      pending = null;
    }
  }

  async function remove(source: ConfiguredSource): Promise<void> {
    if (!view) return;
    pending = source.source_id;
    listError = null;
    try {
      set(await api.removeJobSource(profileId, source.source_id, view.revision ?? null));
      confirming = null;
      message = `Removed ${source.label}. The previous list is kept as a backup.`;
      await tick();
      addHeading?.focus();
    } catch (e) {
      listError = (await stale(e)) ? 'The board list changed in another window. It is reloaded; try again.' : e instanceof Error ? e.message : 'The board could not be removed.';
    } finally {
      pending = null;
    }
  }

  async function previewImport(): Promise<void> {
    importError = null;
    preview = null;
    if (!importText.trim()) {
      importError = 'Paste at least one line.';
      document.getElementById('jobs-import-text')?.focus();
      return;
    }
    try {
      preview = await api.previewJobSourceImport(profileId, importText);
    } catch (e) {
      importError = e instanceof Error ? e.message : 'The list could not be read.';
    }
  }

  async function runImport(): Promise<void> {
    if (!view || !preview) return;
    importing = true;
    importError = null;
    try {
      const count = preview.added.length;
      set(await api.importJobSources(profileId, importText, view.revision ?? null));
      message = `Imported ${count} ${count === 1 ? 'board' : 'boards'}.`;
      importText = '';
      preview = null;
    } catch (e) {
      importError = (await stale(e)) ? 'The board list changed in another window. It is reloaded; preview again.' : e instanceof Error ? e.message : 'The list could not be imported.';
      preview = null;
    } finally {
      importing = false;
    }
  }

  const focusSelf = (el: HTMLElement) => { el.focus(); };
  const err = (path: string) => problemFor(problems, path);
</script>

<section class="jobs-sources" id="jobs-sources" aria-labelledby="jobs-sources-h">
  <h2 id="jobs-sources-h" tabindex="-1">Job boards for {candidateName}</h2>
  <p class="muted">A search reads only the boards below. They are this candidate's own and are saved in the private store, with a backup before each change.</p>
  <p class="vh" role="status" aria-live="polite">{message}</p>

  {#if loadError}
    <div class="banner bad" role="alert"><span>The board list could not be loaded. {loadError}</span><button class="linkbtn" onclick={load}>Try again</button></div>
  {:else if !view}
    <p class="muted" role="status">Loading the board list</p>
  {:else}
    {#if listError}<p class="err" role="alert">{listError}</p>{/if}
    {#if view.capacity?.warning}
      <div class="banner warn" role="note" data-testid="capacity-warning"><span>{view.capacity.warning}</span></div>
    {/if}
    {#if view.sources.length}
      <ul class="jobs-source-rows" aria-label="Configured boards">
        {#each view.sources as source (source.source_id)}
          <li class:off={!source.enabled}>
            <div class="jobs-source-text">
              <b>{source.label}</b>
              <span class="muted small">{source.family_name}{source.identifier && source.identifier !== source.label ? ` · ${source.identifier}` : ''}</span>
              {#if !source.available}
                <span class="small"><span class="chip warn">{source.status_label}</span> {source.reason}</span>
              {:else if source.status === 'link_only'}
                <span class="muted small">{source.reason}</span>
              {/if}
              {#if source.health && source.enabled}
                <span class="small jobs-health-line">
                  <span class="chip {tone(source.health.tone)}">{source.health.label}</span>
                  {#if source.health.cache_age_label}<span class="muted">{source.health.cache_age_label}</span>{/if}
                  {#if source.health.fix_hint}<span>{source.health.fix_hint}</span>{/if}
                </span>
              {/if}
            </div>
            <div class="jobs-inline-actions">
              <label class="check">
                <input type="checkbox" checked={source.enabled} disabled={pending === source.source_id}
                  onchange={(e) => toggle(source, e.currentTarget)} />
                Search this board<span class="vh">: {source.label}</span>
              </label>
              {#if confirming === source.source_id}
                <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
                <div class="jobs-inline-actions jobs-confirm" role="group" aria-label="Remove {source.label}?" tabindex="-1" {@attach focusSelf}
                  onkeydown={(e) => { if (e.key === 'Escape') confirming = null; }}>
                  <span class="small">Remove {source.label}?</span>
                  <button type="button" class="btn" disabled={pending === source.source_id} onclick={() => remove(source)}>Remove board</button>
                  <button type="button" class="btn quiet" onclick={() => (confirming = null)}>Keep it</button>
                </div>
              {:else}
                <button type="button" class="btn quiet" onclick={() => (confirming = source.source_id)}>Remove<span class="vh"> {source.label}</span></button>
              {/if}
            </div>
          </li>
        {/each}
      </ul>
    {:else}
      <p><b>No boards yet.</b> <span class="muted">Add a board below, or paste a board list.</span></p>
    {/if}

    <div class="jobs-sources-forms">
      <form class="jobs-add" onsubmit={add} novalidate aria-labelledby="jobs-add-h">
        <h3 id="jobs-add-h" bind:this={addHeading} tabindex="-1">Add a board</h3>
        {#if addError}<p class="err" role="alert">{addError}</p>{/if}
        <div class="f">
          <label for="jobs-add-family">Source</label>
          <select id="jobs-add-family" bind:this={familySelect} bind:value={family} aria-describedby="jobs-add-family-help">
            {#each addable as option (option.family)}<option value={option.family}>{option.name}</option>{/each}
          </select>
          <p id="jobs-add-family-help" class="muted small">Sources that cannot be added are listed under “Unavailable sources” with the reason.</p>
        </div>
        {#if chosen?.identifier}
          <div class="f">
            <label for="jobs-add-identifier">{chosen.identifier.label}</label>
            <input id="jobs-add-identifier" type="text" bind:value={identifier} autocomplete="off" spellcheck="false"
              aria-invalid={err('identifier') ? 'true' : undefined}
              aria-describedby={err('identifier') ? 'jobs-add-identifier-err' : 'jobs-add-identifier-help'} />
            {#if err('identifier')}<p id="jobs-add-identifier-err" class="err">{err('identifier')}</p>
            {:else}<p id="jobs-add-identifier-help" class="muted small">{chosen.identifier.hint}</p>{/if}
          </div>
        {/if}
        {#if chosen?.needs_careers_url}
          <div class="f">
            <label for="jobs-add-careers_url">Careers page address</label>
            <input id="jobs-add-careers_url" type="url" bind:value={careersUrl} autocomplete="off" spellcheck="false"
              aria-invalid={err('careers_url') ? 'true' : undefined} aria-describedby={err('careers_url') ? 'jobs-add-careers_url-err' : undefined} />
            {#if err('careers_url')}<p id="jobs-add-careers_url-err" class="err">{err('careers_url')}</p>{/if}
          </div>
        {/if}
        {#if chosen?.regions.length}
          <div class="f">
            <label for="jobs-add-region">Region</label>
            <select id="jobs-add-region" bind:value={region}>
              <option value="">{chosen.regions[0].label} (usual)</option>
              {#each chosen.regions.slice(1) as option (option.value)}<option value={option.value}>{option.label}</option>{/each}
            </select>
          </div>
        {/if}
        <div class="f">
          <label for="jobs-add-company">Company name {chosen?.needs_company ? '' : '(optional)'}</label>
          <input id="jobs-add-company" type="text" bind:value={company} autocomplete="off"
            aria-invalid={err('company') ? 'true' : undefined} aria-describedby={err('company') ? 'jobs-add-company-err' : undefined} />
          {#if err('company')}<p id="jobs-add-company-err" class="err">{err('company')}</p>{/if}
        </div>
        <div><button type="submit" class="btn primary" disabled={adding || !chosen}>{adding ? 'Adding' : 'Add board'}</button></div>
      </form>

      <div class="jobs-import" aria-labelledby="jobs-import-h" role="group">
        <h3 id="jobs-import-h">Paste a board list</h3>
        <div class="f">
          <label for="jobs-import-text">Board list, one per line</label>
          <textarea id="jobs-import-text" rows="5" bind:value={importText} spellcheck="false"
            aria-describedby="jobs-import-help" oninput={() => (preview = null)}></textarea>
          <p id="jobs-import-help" class="muted small">Lines like <code>ats:lever:board</code>, <code>ats:greenhouse:board:Company</code>, <code>personio:tenant</code> or <code>softgarden:tenant</code>. Lines starting with # are ignored.</p>
        </div>
        {#if importError}<p class="err" role="alert">{importError}</p>{/if}
        <div class="jobs-inline-actions">
          <button type="button" class="btn" onclick={previewImport}>Check the list</button>
          {#if preview?.valid}
            <button type="button" class="btn primary" disabled={importing} onclick={runImport}>
              {importing ? 'Importing' : `Import ${preview.added.length} ${preview.added.length === 1 ? 'board' : 'boards'}`}
            </button>
          {/if}
        </div>
        {#if preview}
          <div class="jobs-preview-list" role="status">
            {#if preview.added.length}
              <p class="small">Would add: {preview.added.map((s) => s.label).join(', ')}.</p>
            {:else}
              <p class="small">There are no new boards in this list.</p>
            {/if}
            {#if preview.issues.length}
              <p class="err small">Fix these lines first:</p>
              <ul class="small">
                {#each preview.issues as issue (issue.line)}<li>Line {issue.line}: {issue.message}</li>{/each}
              </ul>
            {/if}
          </div>
        {/if}
      </div>
    </div>

    <CatalogueBrowser bind:this={catalogue} {api} {profileId} revision={view.revision ?? null} onadded={added} />

    <details class="jobs-families">
      <summary>Unavailable sources ({unavailable.length})</summary>
      <ul>
        {#each unavailable as option (option.family)}
          <li><b>{option.name}</b> <span class="chip warn">{option.status_label}</span> <span class="muted small">{option.reason}{option.verified_on ? ` Checked ${option.verified_on}.` : ''}</span></li>
        {/each}
      </ul>
    </details>
  {/if}
</section>
