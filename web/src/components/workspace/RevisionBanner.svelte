<script lang="ts">
  import { bannerText, isLatest, letterChanged, originalBannerText } from '../../lib/revisions';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';

  /**
   * One line above the document saying which saved version is on screen, with a way to switch.
   * On the cover letter it speaks only when the letter differs between the original and the version
   * shown; a CV-only revision leaves the letter as it was.
   */
  let { store, subject = 'cv' }: { store: WorkspaceStore; subject?: 'cv' | 'letter' } = $props();

  const entry = $derived(store.shownEntry);
  const timeline = $derived(store.timeline);
  const differs = $derived(subject === 'cv' || letterChanged(store.detail?.content, store.viewContent));
</script>

{#if store.revisionError}
  <div class="banner warn" role="status" data-revision-banner="error">
    <span>{store.revisionError} The original draft is shown.</span>
    <span class="banner-actions"><button class="linkbtn" data-act="retry-revision" onclick={() => store.ensureContent()}>Try again</button></span>
  </div>
{:else if entry && store.showingRevision && differs}
  <div class="banner" data-revision-banner="revision">
    <span>{bannerText(timeline, entry, subject)}{#if store.canRerender && subject === 'cv'}{' '}A revision is read-only: to edit wording, show the original draft.{/if}</span>
    <span class="banner-actions">
      {#if !isLatest(timeline, entry)}<button class="linkbtn" data-act="show-latest" onclick={() => store.select('auto')}>Show the latest revision</button>{/if}
      <button class="linkbtn" data-act="show-original" onclick={() => store.select('original')}>Show the original draft</button>
    </span>
  </div>
{:else if timeline.length > 0 && store.choice === 'original'}
  <div class="banner" data-revision-banner="original">
    <span>{originalBannerText(timeline)}</span>
    <span class="banner-actions"><button class="linkbtn" data-act="show-latest" onclick={() => store.select('auto')}>Show the latest revision</button></span>
  </div>
{/if}
