<script lang="ts">
  import type { LayoutPreview } from '../../api/generated';
  import { ApiError } from '../../api/http';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';

  /**
   * "Compare CV page breaks" (parity with Streamlit's Documents tab, WP12): render a balanced
   * layout from the saved CV text, compare where the pages end, and optionally save that PDF
   * beside the original. Free: no model is called, and the saved CV is never changed.
   */
  let { store }: { store: WorkspaceStore } = $props();

  let preview = $state<LayoutPreview | null>(null);
  let busy = $state(false);
  let saving = $state(false);
  let problem = $state<string | null>(null);
  let saved = $state<string | null>(null);

  const mm = (values: unknown[]) => values.map((v) => (typeof v === 'number' ? `${v.toFixed(0)} mm` : String(v))).join(' / ');

  async function make(): Promise<void> {
    busy = true;
    problem = null;
    saved = null;
    try {
      preview = await store.api.layoutPreview(store.profileId, store.jobId);
      store.say('Layout preview ready. Compare the page ends, then save it or leave it.');
    } catch (error) {
      problem = `Could not render the layout preview. ${error instanceof Error ? error.message : ''}`.trim();
    } finally {
      busy = false;
    }
  }

  async function save(): Promise<void> {
    if (!preview) return;
    saving = true;
    problem = null;
    try {
      saved = await store.api.saveLayoutPreview(store.profileId, store.jobId, preview.preview_id);
      store.say(`Saved ${saved} beside the original CV. The original is unchanged.`);
    } catch (error) {
      problem = error instanceof ApiError && error.code === 'stale_source'
        ? 'The saved CV changed since this preview. Make a fresh preview before saving.'
        : `Could not save the layout preview. ${error instanceof Error ? error.message : ''}`.trim();
    } finally {
      saving = false;
    }
  }
</script>

<details class="layout-preview" data-layout-preview>
  <summary>Compare CV page breaks (free)</summary>
  <p class="muted small">Renders a balanced layout from the saved CV text. The saved PDF is not changed, and no model is called.</p>
  <p><button class="btn" data-act="layout-preview" disabled={busy} onclick={make}>{busy ? 'Rendering the preview' : 'Preview alternative CV layout'}</button></p>
  {#if problem}<p class="err" role="alert">{problem}</p>{/if}
  {#if preview}
    <div class="tbl-wrap"><table>
      <caption class="vh">Pages and blank space at the end of each page</caption>
      <thead><tr><th>Layout</th><th class="n">Pages</th><th>Blank space at page ends</th></tr></thead>
      <tbody>{#each preview.rows as row (row.label)}<tr><td>{row.label}</td><td class="n">{row.page_count ?? 'Not counted'}</td><td>{mm(row.blank_tails_mm ?? [])}</td></tr>{/each}</tbody>
    </table></div>
    <p>
      <button class="btn primary" data-act="layout-save" disabled={saving || saved !== null} onclick={save}>{saving ? 'Saving' : 'Save preview to the application'}</button>
      <a class="linkbtn" href={preview.pdf_url} target="_blank" rel="noopener">Open the preview PDF</a>
    </p>
    {#if saved}<p role="status">Saved <span class="num">{saved}</span> beside the original CV.</p>{/if}
  {/if}
</details>
