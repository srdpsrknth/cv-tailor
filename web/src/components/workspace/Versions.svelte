<script lang="ts">
  import type { WorkspaceStore } from '../../lib/workspace.svelte';

  /**
   * The saved versions of this application: every re-render, newest first, then the original
   * draft, which is never changed. Each version has a preview and a download per file.
   */
  let { store, onpreview }: { store: WorkspaceStore; onpreview?: (revision: string | null) => void } = $props();

  const s = $derived(store.edit);
  const originals = $derived((store.detail?.artifacts ?? []).filter((a) => a.kind === 'pdf' || a.kind === 'docx'));

  const kindOf = (name: string) => (name.endsWith('.pdf') ? 'PDF' : name.endsWith('.docx') ? 'Word' : name.endsWith('.txt') ? 'Text' : 'File');
  const docOf = (name: string) => (/cover_letter/i.test(name) ? 'Cover letter' : 'CV');
  const previewName = (names: string[] | undefined) => (names ?? []).find((n) => n.endsWith('.pdf') && !/cover_letter/i.test(n));
</script>

<details class="versions" data-versions open={s.revisions.length > 0}>
  <summary>Saved versions <span class="count num">{s.revisions.length + 1}</span></summary>
  <ol class="vlist" aria-label="Versions, newest first">
    {#each s.revisions as r (r.id)}
      <li data-version={s.versionNumber(r.id)}>
        <div class="vhead">
          <b>{s.versionLabel(r)}</b>
          <span class="muted small">
            density {s.presetLabel(r.layout_preset ?? 'auto')}, {r.cv_pages ?? '?'} CV {r.cv_pages === 1 ? 'page' : 'pages'}{#if r.cover_letter_words != null}, letter {r.cover_letter_words} words{/if}
          </span>
        </div>
        {#if r.warnings?.length}
          <ul class="vwarn">{#each r.warnings as w (w)}<li><span class="st-word warn">Warning:</span> {w}</li>{/each}</ul>
        {/if}
        <div class="vacts">
          {#if previewName(r.artifacts) && onpreview}
            <button class="btn" data-act="preview" aria-label={`Preview ${s.versionLabel(r)}`} onclick={() => onpreview?.(r.id)}>Preview</button>
          {/if}
          {#each r.artifacts ?? [] as name (name)}
            <a class="btn" href={store.renderRevisionUrl(r.id, name)} download={name}
              aria-label={`Download ${docOf(name)} ${kindOf(name)}, ${s.versionLabel(r)}`}>{docOf(name)} {kindOf(name)}</a>
          {/each}
        </div>
      </li>
    {/each}
    <li data-version="original">
      <div class="vhead"><b>Original draft</b><span class="muted small">as generated. Never changed by editing or re-rendering.</span></div>
      <div class="vacts">
        {#if onpreview}<button class="btn" data-act="preview-original" aria-label="Preview the original draft" onclick={() => onpreview?.(null)}>Preview</button>{/if}
        {#each originals as a (a.name)}
          <a class="btn" href={store.artifactUrl(a.name)} download={a.name} aria-label={`Download ${a.label}, original draft`}>{a.label}</a>
        {/each}
      </div>
    </li>
  </ol>
</details>
