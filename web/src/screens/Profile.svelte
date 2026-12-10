<script lang="ts">
  import { getContext, onMount, tick } from 'svelte';
  import type { ApiClient } from '../api/types';
  import EditReview from '../components/profile/EditReview.svelte';
  import FieldNode from '../components/profile/FieldNode.svelte';
  import SectionOrder from '../components/profile/SectionOrder.svelte';
  import SidecarStatus from '../components/profile/SidecarStatus.svelte';
  import WorkAuthorization from '../components/profile/WorkAuthorization.svelte';
  import SyncConflicts from '../components/sync/SyncConflicts.svelte';
  import type { SyncConflict, SyncConflictResolved } from '../api/generated';
  import type { ConflictChoice } from '../lib/conflicts';
  import type { CandidateStore } from '../lib/candidate.svelte';
  import { ProfileEditor } from '../lib/profile.svelte';
  import { fieldId, getAt, HIDDEN_KEYS, humanize, type Json, pathLabel } from '../lib/profileedit';
  import '../styles/profile.css';

  let { api, profileId, candidateName }: { api: ApiClient; profileId: string; candidateName: string } = $props();

  const candidates = getContext<CandidateStore>('candidates');
  // The client and profile are fixed for this screen's life: it is re-created when the candidate changes.
  // svelte-ignore state_referenced_locally
  const editor = new ProfileEditor(api, profileId);

  /** Sections the generic editor draws. `rules` and the CV order have their own cards. */
  const OWN_CARDS = ['rules', 'cv_section_order', 'cv_hidden_sections'];
  const SECTION_LABELS: Record<string, string> = { summary_base: 'Summary' };
  const sectionKeys = $derived(Object.keys(editor.draft).filter((k) => !HIDDEN_KEYS.includes(k) && !OWN_CARDS.includes(k)));
  const label = (key: string) => SECTION_LABELS[key] ?? humanize(key);
  const count = (key: string): string => {
    const v = getAt(editor.draft, [key]);
    return Array.isArray(v) ? `${v.length}` : '';
  };

  let summaryHeading: HTMLElement | undefined = $state();
  let notice: HTMLElement | undefined = $state();

  /** Sync conflict copies of profile.yaml or its sidecars (F4), from the server. */
  let conflicts = $state<SyncConflict[]>([]);
  const conflictBlocked = $derived(editor.dirty ? 'Save or discard your unsaved edits before choosing a version.' : null);

  async function loadConflicts(): Promise<void> {
    try {
      conflicts = await api.getProfileConflicts(profileId);
    } catch {
      conflicts = [];
    }
  }

  function conflictResolved(result: SyncConflictResolved, choice: ConflictChoice): void {
    conflicts = result.conflicts;
    if (choice.keep === 'copy') void editor.reload();
  }

  onMount(() => {
    void editor.load();
    void loadConflicts();
    return candidates.registerDirtyCheck(() => editor.dirty);
  });

  // After a failed review, move focus to the first field with a problem (or the summary if it is not on screen).
  $effect(() => {
    const path = editor.focusPath;
    if (!path) return;
    editor.focusPath = null;
    void tick().then(() => {
      const el = document.getElementById(fieldId(path));
      if (el) el.focus();
      else summaryHeading?.focus();
    });
  });
  $effect(() => {
    if (editor.phase === 'saved') void tick().then(() => notice?.focus());
  });

  function goToProblem(path: string): void {
    const parts = path.match(/[^.[\]]+/g) ?? [];
    const el = document.getElementById(fieldId(parts.map((p) => (/^\d+$/.test(p) ? Number(p) : p))));
    if (el) { el.closest('details')?.setAttribute('open', ''); el.focus(); }
  }
</script>

<section class="view pf" aria-labelledby="screen-title">
  <div class="wshead">
    <div>
      <h1 id="screen-title" tabindex="-1">Profile</h1>
      <p class="sub">The facts every document for {candidateName} is built from. Changes are checked, backed up and shown to you before they are saved.</p>
    </div>
  </div>

  <p class="vh" role="status" aria-live="polite">{editor.live}</p>

  <SyncConflicts {conflicts} blocked={conflictBlocked} onresolved={conflictResolved}
                 resolve={(choice) => api.resolveProfileConflict(profileId, choice)} />

  {#if editor.phase === 'loading' && !editor.loadError}
    <p class="muted" role="status">Loading profile</p>
  {:else if editor.loadError}
    <div class="banner warn" role="alert"><span>The profile could not be loaded. {editor.loadError}</span><button class="linkbtn" onclick={() => editor.load()}>Try again</button></div>
  {:else}
    {#if editor.phase === 'saved' && editor.backup}
      <div class="banner" tabindex="-1" bind:this={notice}>
        <span><b>Saved to your profile.</b> The backup is <span class="num">{editor.backup}</span>, beside your profile in the private store.</span>
      </div>
    {/if}

    {#if editor.error}
      <div class="banner bad" role="alert">
        <span>{editor.error.message}</span>
        {#if editor.error.code === 'stale_profile'}
          <button class="linkbtn" onclick={() => editor.reload()}>Reload the profile (discards your edits)</button>
        {/if}
      </div>
    {/if}

    {#if editor.problems.length}
      <div class="banner bad pf-problems" role="alert">
        <div>
          <h2 tabindex="-1" bind:this={summaryHeading}>{editor.problems.length === 1 ? '1 thing to fix' : `${editor.problems.length} things to fix`} before saving</h2>
          <ul>
            {#each editor.problems as problem (problem.path + problem.message)}
              <li><button type="button" class="linkbtn" onclick={() => goToProblem(problem.path)}>{problem.path || 'Profile'}</button>: {problem.message}</li>
            {/each}
          </ul>
        </div>
      </div>
    {/if}

    <EditReview {editor} />

    {#each sectionKeys as key (key)}
      {@const value = getAt(editor.draft, [key]) as Json | undefined}
      <details class="pf-section" open={key === 'identity' || editor.problems.some((p) => p.path === key || p.path.startsWith(`${key}.`) || p.path.startsWith(`${key}[`)) || undefined}>
        <summary><h2>{label(key)}</h2>{#if count(key)}<span class="muted num">{count(key)}</span>{/if}</summary>
        <div class="pf-body">
          {#if value === null}
            <p class="muted">Not set in this profile. Add it in profile.yaml if you need it.</p>
          {:else}
            <FieldNode {editor} path={[key]} label={label(key)} />
          {/if}
        </div>
      </details>
    {/each}

    <SectionOrder {editor} />
    <WorkAuthorization {editor} />
    <SidecarStatus sidecars={editor.sidecars} />

    <section class="pf-card" aria-labelledby="newprofile-h">
      <h2 id="newprofile-h">Another profile</h2>
      <p>Creating or importing a profile is not available in the app yet. Use the command line, from the project folder:</p>
      <!-- svelte-ignore a11y_no_noninteractive_tabindex (a scrollable region must be reachable by keyboard) -->
      <pre class="pf-cli" tabindex="0">python cvtailor.py profile new &lt;profile-id&gt; --name "Full Name" --email name@example.com</pre>
      <!-- svelte-ignore a11y_no_noninteractive_tabindex (a scrollable region must be reachable by keyboard) -->
      <pre class="pf-cli" tabindex="0">python cvtailor.py profile import &lt;path-to-profile.yaml&gt; --profile-id &lt;profile-id&gt;</pre>
      <p class="muted small">Then reopen this page. See the setup guide for the project's Python.</p>
    </section>

    <div class="pf-bar" role="region" aria-label="Unsaved changes">
      <span class="pf-count" aria-live="off">
        {#if editor.dirty}<b>{editor.operations.length}</b> unsaved {editor.operations.length === 1 ? 'edit' : 'edits'}{:else}No unsaved edits{/if}
      </span>
      <button type="button" class="btn" disabled={!editor.dirty || editor.phase === 'planning' || editor.phase === 'saving'} onclick={() => editor.discard()}>Discard edits</button>
      <button type="button" class="btn primary" disabled={!editor.dirty || editor.phase === 'planning' || editor.phase === 'saving' || editor.phase === 'reviewing'} onclick={() => editor.review()}>
        {editor.phase === 'planning' ? 'Checking…' : 'Review changes'}
      </button>
    </div>
  {/if}
</section>
