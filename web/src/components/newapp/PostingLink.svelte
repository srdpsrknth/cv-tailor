<script lang="ts">
  import { tick } from 'svelte';
  import type { NewAppStore } from '../../lib/newapp.svelte';
  import { importMethodLabel, postedDayLabel } from '../../lib/newapp';

  /**
   * "Paste a posting link" (R20): one read of one page, started by the button, through the
   * server's safe importer. What was read is shown for checking first; the form changes only
   * after "Use this posting", and every field stays editable. A refusal says what to do
   * instead, and the paste box below keeps working.
   */
  let { store }: { store: NewAppStore } = $props();

  const preview = $derived(store.linkPreview);
  const reading = $derived(store.linkStatus === 'reading');
  const replaces = $derived(store.text.trim() !== '');

  async function read(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    await store.readLink();
    await tick();
    if (store.linkPreview) document.getElementById('np-link-preview')?.focus();
  }

  async function use(): Promise<void> {
    store.useLinkPreview();
    await tick();
    document.getElementById('np-posting')?.focus();
  }

  async function discard(): Promise<void> {
    store.discardLinkPreview();
    await tick();
    document.getElementById('np-link')?.focus();
  }
</script>

<div class="na-block na-link">
  <form class="f" onsubmit={read} novalidate>
    <label for="np-link">Paste a posting link <span class="muted">(optional)</span></label>
    <div class="na-link-row">
      <input id="np-link" type="url" inputmode="url" autocomplete="off" spellcheck="false" value={store.link}
        oninput={(e) => store.setLink(e.currentTarget.value)} placeholder="https://"
        aria-invalid={store.linkStatus === 'failed' ? 'true' : undefined}
        aria-describedby="np-link-help np-link-problem" />
      <button type="submit" class="btn" disabled={reading} aria-disabled={reading}>
        {reading ? 'Reading…' : 'Read the posting'}
      </button>
    </div>
    <span class="help" id="np-link-help">CV Tailor opens this one page, only if the site allows automated reading. No AI is used and nothing is saved.</span>
    <p class="na-problem" id="np-link-problem" role="status" aria-live="polite">
      {#if store.linkStatus === 'failed'}<span class="na-mark" aria-hidden="true">!</span> {store.linkError}{/if}
    </p>
    <p class="vh" role="status" aria-live="polite">{reading ? 'Reading the page.' : ''}</p>
  </form>

  {#if preview}
    <section class="na-preview" id="np-link-preview" tabindex="-1" aria-labelledby="np-link-preview-title">
      <h3 id="np-link-preview-title">Check what was read</h3>
      <dl class="na-facts">
        <div><dt>Role</dt><dd>{preview.title || 'Not stated'}</dd></div>
        <div><dt>Company</dt><dd>{preview.company || 'Not stated'}</dd></div>
        <div><dt>Location</dt><dd>{preview.location || 'Not stated'}</dd></div>
        <div><dt>Posted on</dt><dd>{postedDayLabel(preview.date_posted)}</dd></div>
        {#if preview.valid_through}<div><dt>Closes on</dt><dd>{postedDayLabel(preview.valid_through)}</dd></div>{/if}
        {#if preview.employment_type}<div><dt>Employment</dt><dd>{preview.employment_type}</dd></div>{/if}
        {#if preview.salary}<div><dt>Salary</dt><dd>{preview.salary}</dd></div>{/if}
        <div><dt>Read from</dt><dd>{importMethodLabel(preview.method)}</dd></div>
        <div class="na-wide"><dt>Source</dt><dd class="na-provenance">{preview.provenance.source}: {preview.provenance.url}</dd></div>
      </dl>
      {#if preview.notes.length}
        <ul class="na-notes">
          {#each preview.notes as note (note)}<li>{note}</li>{/each}
        </ul>
      {/if}
      <!-- A scrollable region must be reachable by keyboard. -->
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <pre class="na-posting na-preview-text" role="region" tabindex="0" aria-label="Posting text that was read">{preview.description}</pre>
      <p class="help">{replaces ? 'Using it replaces the posting text and details in the form.' : 'Using it fills the form.'} You can edit everything afterwards.</p>
      <div class="na-actions">
        <button type="button" class="btn primary" onclick={use}>Use this posting</button>
        <button type="button" class="btn" onclick={discard}>Discard</button>
      </div>
    </section>
  {/if}
</div>
