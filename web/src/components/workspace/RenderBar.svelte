<script lang="ts">
  import { tick } from 'svelte';
  import '../../styles/edit.css';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';

  /**
   * Manual edits, the density preset and "Re-render (free)". Re-rendering never changes the
   * original: it saves a new version and says so. A failed check is shown as a visible alert
   * with every problem the server found, and nothing is saved.
   */
  let { store, onpreview }: { store: WorkspaceStore; onpreview?: (revision: string) => void } = $props();

  const s = $derived(store.edit);
  const presets = $derived(s.limits?.layout_presets ?? [{ id: 'auto', label: 'Automatic' }]);
  const outcome = $derived(s.outcome);
  let result = $state<HTMLElement | undefined>();

  // A refused re-render takes keyboard focus, so the problems are not missed.
  let seen = 0;
  $effect(() => {
    const seq = s.outcomeSeq;
    if (seq === seen) return;
    seen = seq;
    if (s.outcome && s.outcome.kind !== 'saved') void tick().then(() => result?.focus());
  });

  const versionName = $derived(outcome?.kind === 'saved' ? s.versionLabel(outcome.revision) : '');
  const summary = $derived.by(() => {
    if (outcome?.kind !== 'saved') return '';
    const r = outcome.revision;
    const parts = [`${r.cv_pages ?? '?'} CV ${r.cv_pages === 1 ? 'page' : 'pages'}`];
    if (r.cover_letter_words != null) parts.push(`letter ${r.cover_letter_words} words`);
    parts.push(`density ${s.presetLabel(r.layout_preset ?? 'auto')}`);
    return `${parts.join(', ')}.`;
  });
</script>

<div class="renderbar" role="group" aria-label="Manual edits and re-render">
  <span class="note" id="edit-note" data-edit-note>{store.editable ? s.note : 'This version is read-only. Start a revision from it to edit it, or show the latest version.'}</span>
  <div class="edits">
    <label class="field-inline">Density
      <select bind:value={s.preset} disabled={s.rendering || !store.editable} data-density>
        {#each presets as p (p.id)}<option value={p.id}>{p.label}</option>{/each}
      </select>
    </label>
    {#if s.count > 0}
      <button class="btn quiet" data-act="discard-edits" disabled={s.rendering} onclick={() => s.discard()}>Discard edits</button>
    {/if}
    <button class="btn primary" data-act="rerender" aria-describedby="edit-note" disabled={!s.canRender || !store.editable} onclick={() => s.render()}>
      {s.rendering ? 'Rendering' : 'Re-render (free)'}
    </button>
  </div>
</div>
<p class="note muted renderbar-help">Re-rendering is free: no model is called. It saves a new version built on the version you are on. Earlier versions and the original draft are never changed.</p>

{#if outcome}
  <div bind:this={result} class="render-result" class:warn={outcome.kind !== 'saved'} tabindex="-1"
    role={outcome.kind === 'saved' ? 'status' : 'alert'} data-render-result={outcome.kind}>
    {#if outcome.kind === 'saved'}
      <p><b>Saved as {versionName}.</b> Earlier versions and the original draft are unchanged.
        {#if onpreview}<button class="linkbtn" data-act="preview-new" onclick={() => onpreview?.(outcome.revision.id)}>Preview the PDF</button>{/if}</p>
      <p class="muted small">{summary}</p>
      {#if outcome.warnings.length}
        <ul class="checks" aria-label="Checks on this version">
          {#each outcome.warnings as w (w)}
            <li><svg width="16" height="16" aria-hidden="true"><path d="M8 2 15 14H1z" fill="var(--warn)"/></svg>
              <div><div class="t"><span class="st-word warn">Warning:</span> {w}</div></div></li>
          {/each}
        </ul>
      {:else}
        <p class="muted small">The page and word limits are met.</p>
      {/if}
    {:else if outcome.kind === 'invalid'}
      <p><b>Not saved: the checks found {outcome.problems.length} {outcome.problems.length === 1 ? 'problem' : 'problems'}.</b> Nothing was changed. Fix the wording and render again.</p>
      <ul class="checks">
        {#each outcome.problems as problem (problem)}
          <li><svg width="16" height="16" aria-hidden="true"><path d="M8 2 15 14H1z" fill="var(--bad)"/></svg>
            <div><div class="t"><span class="st-word bad">Problem:</span> {problem}</div></div></li>
        {/each}
      </ul>
    {:else if outcome.kind === 'stale'}
      <p><b>Not saved: the saved documents changed.</b> {outcome.message} Reload this page to start from the latest version; your edits are kept until you do.</p>
    {:else}
      <p><b>Not saved.</b> {outcome.message} Nothing was changed.</p>
    {/if}
  </div>
{/if}
