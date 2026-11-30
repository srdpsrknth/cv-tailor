<script lang="ts">
  import type { RevisionEntry } from '../../api/generated';
  import { revisionTime } from '../../lib/edits';
  import { builtOn, isLatest, kindLabel, savedLabel, summaryOf } from '../../lib/revisions';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';

  /**
   * The saved versions of this application as one chain, newest first, then the original draft, which is
   * never changed. Each version says what it changed and which version it was built on, and has a preview
   * and a download per file. An older version can be restored (a new copy, nothing removed) or used to
   * start a new revision from.
   */
  let { store, onpreview }: { store: WorkspaceStore; onpreview?: (revision: string | null) => void } = $props();

  const s = $derived(store.edit);
  const timeline = $derived(store.timeline);
  const originals = $derived((store.detail?.artifacts ?? []).filter((a) => a.kind === 'pdf' || a.kind === 'docx'));

  /** The server's chain, or (an older server, or the mock) the edit re-renders this session knows, each on its own. */
  const rows = $derived<RevisionEntry[]>(
    timeline.length > 0
      ? timeline
      : s.revisions.map((r) => ({
          id: r.id, kind: 'render', number: s.versionNumber(r.id), label: 'edited', claim: null, pages: r.cv_pages ?? null,
          saved_at: (revisionTime(r.id) ?? new Date(0)).toISOString(), files: [], parent: null, parent_number: null,
          summary: '', layout_preset: r.layout_preset ?? null,
        })),
  );
  const chained = $derived(timeline.length > 0);

  const kindOf = (name: string) => (name.endsWith('.pdf') ? 'PDF' : name.endsWith('.docx') ? 'Word' : name.endsWith('.txt') ? 'Text' : 'File');
  const docOf = (name: string) => (/cover_letter/i.test(name) ? 'Cover letter' : 'CV');
  const previewName = (names: string[] | undefined) => (names ?? []).find((n) => n.endsWith('.pdf') && !/cover_letter/i.test(n));
  const recordOf = (id: string) => s.revisions.find((r) => r.id === id);
  /** The files a version holds: a suggested addition keeps the CV only, an edit or restored copy keeps what the re-render made. */
  function filesOf(r: RevisionEntry): { label: string; name: string; href: string }[] {
    if (r.kind === 'claim') {
      return [['PDF', 'cv.pdf'], ['Word', 'cv.docx'], ['Text', 'cv.txt']].map(([label, name]) => ({ label: `CV ${label}`, name, href: store.claimFileUrl(r.id, label) }));
    }
    return (recordOf(r.id)?.artifacts ?? []).map((name) => ({ label: `${docOf(name)} ${kindOf(name)}`, name, href: store.renderRevisionUrl(r.id, name) }));
  }
  const canPreview = (r: RevisionEntry) => r.kind === 'claim' || Boolean(previewName(recordOf(r.id)?.artifacts));
  const name = (r: RevisionEntry) => `Version ${r.number}`;
  const shownId = $derived(store.shownEntry?.id ?? null);
  const baseId = $derived(store.baseId);
</script>

<details class="versions" data-versions open={rows.length > 0}>
  <summary>Saved versions <span class="count num">{rows.length + 1}</span></summary>
  {#if chained}
    <div class="vtools">
      <button class="btn" data-act="open-folder" onclick={() => store.openRevisionsFolder()}>Open the Revisions folder</button>
      <span class="muted small">Every version is also copied there, numbered in the order it was made.</span>
    </div>
  {/if}
  {#if store.notice}
    <p class="vnotice" class:bad={store.notice.kind === 'error'} role={store.notice.kind === 'error' ? 'alert' : 'status'} data-version-notice={store.notice.kind}>{store.notice.text}</p>
  {/if}
  <ol class="vlist" aria-label="Versions, newest first">
    {#each rows as r (r.id)}
      {@const record = recordOf(r.id)}
      <li data-version={r.number} data-version-id={r.id} data-shown={shownId === r.id ? 'true' : undefined}>
        <div class="vhead">
          <b>{name(r)}</b>
          {#if chained && isLatest(timeline, r)}<span class="vtag">Latest</span>{/if}
          {#if chained && baseId === r.id && !isLatest(timeline, r)}<span class="vtag">Next version builds on this</span>{/if}
          <span class="muted small">
            {#if chained}{kindLabel(r)}, {savedLabel(r.saved_at)}, {builtOn(r)}{:else}{savedLabel(r.saved_at)}{/if}
          </span>
        </div>
        {#if chained}<p class="vsummary" data-version-summary>{summaryOf(r)}</p>{/if}
        <p class="muted small">
          {#if record}density {s.presetLabel(record.layout_preset ?? 'auto')}, {/if}{r.pages ?? '?'} CV {r.pages === 1 ? 'page' : 'pages'}{#if record?.cover_letter_words != null}, letter {record.cover_letter_words} words{/if}
        </p>
        {#if record?.warnings?.length}
          <ul class="vwarn">{#each record.warnings as w (w)}<li><span class="st-word warn">Warning:</span> {w}</li>{/each}</ul>
        {/if}
        <div class="vacts">
          {#if canPreview(r) && onpreview}
            <button class="btn" data-act="preview" aria-label={`Preview ${name(r)}`} onclick={() => onpreview?.(r.id)}>Preview</button>
          {/if}
          {#if chained && !isLatest(timeline, r) && store.canRerender}
            <button class="btn" data-act="start-from" aria-label={`Start a revision from ${name(r)}`} disabled={baseId === r.id && shownId === r.id}
              onclick={() => store.request('start', r.id)}>Start a revision from this version</button>
            <button class="btn" data-act="restore" aria-label={`Restore ${name(r)}`} disabled={store.restoring !== null}
              onclick={() => store.request('restore', r.id)}>{store.restoring === r.id ? 'Restoring' : 'Restore'}</button>
          {/if}
          {#each filesOf(r) as f (f.name)}
            <a class="btn" href={f.href} download={f.name} aria-label={`Download ${f.label}, ${name(r)}`}>{f.label}</a>
          {/each}
        </div>
      </li>
    {/each}
    <li data-version="original" data-shown={shownId === null && chained ? 'true' : undefined}>
      <div class="vhead">
        <b>Original draft</b>
        {#if chained && baseId === null}<span class="vtag">Next version builds on this</span>{/if}
        <span class="muted small">as generated. Never changed by editing or re-rendering.</span>
      </div>
      <div class="vacts">
        {#if onpreview}<button class="btn" data-act="preview-original" aria-label="Preview the original draft" onclick={() => onpreview?.(null)}>Preview</button>{/if}
        {#if chained && store.canRerender}
          <button class="btn" data-act="start-from-original" aria-label="Start a revision from the original draft" disabled={baseId === null && shownId === null}
            onclick={() => store.request('start', 'original')}>Start a revision from this version</button>
          <button class="btn" data-act="restore-original" aria-label="Restore the original draft" disabled={store.restoring !== null}
            onclick={() => store.request('restore', 'original')}>{store.restoring === 'original' ? 'Restoring' : 'Restore'}</button>
        {/if}
        {#each originals as a (a.name)}
          <a class="btn" href={store.artifactUrl(a.name)} download={a.name} aria-label={`Download ${a.label}, original draft`}>{a.label}</a>
        {/each}
      </div>
    </li>
  </ol>
</details>
