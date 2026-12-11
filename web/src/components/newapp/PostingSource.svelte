<script lang="ts">
  import type { NewAppStore } from '../../lib/newapp.svelte';
  import { provenanceLine } from '../../lib/newapp';

  /**
   * Where the posting came from (WP12): saved with the application as plain text. Filled in from
   * a Jobs hand-off (R19) or a pasted link (R20), with the source in words and when it was added;
   * typed for a pasted posting. Both fields are optional.
   */
  let { store }: { store: NewAppStore } = $props();

  let urlTouched = $state(false);
  const problem = $derived(urlTouched || store.confirming ? store.urlProblem : null);
  const fromJobs = $derived(
    store.handoffProvenance !== null && (store.handoffProvenance.url ?? '') === store.url.trim() && store.url.trim() !== '',
  );
</script>

<div class="na-block">
  <h2>Where the posting came from</h2>
  <div class="na-two">
    <div class="f">
      <label for="np-url">Posting URL <span class="muted">(optional)</span></label>
      <input id="np-url" type="url" inputmode="url" autocomplete="off" spellcheck="false" value={store.url}
        oninput={(e) => store.setUrl(e.currentTarget.value)} onblur={() => (urlTouched = true)}
        aria-invalid={problem ? 'true' : undefined} aria-describedby="np-url-help np-url-problem" />
      <span class="help" id="np-url-help">
        {#if fromJobs}{provenanceLine(store.handoffProvenance)}{:else}An http or https address, saved as text with the application. To read a posting from its page, use “Paste a posting link”.{/if}
      </span>
      <p class="na-problem" id="np-url-problem" role="status" aria-live="polite">
        {#if problem}<span class="na-mark" aria-hidden="true">!</span> {problem}{/if}
      </p>
    </div>
    <div class="f">
      <label for="np-posted">Posted on <span class="muted">(optional)</span></label>
      <input id="np-posted" type="date" value={store.postedOn} oninput={(e) => store.setPostedOn(e.currentTarget.value)} aria-describedby="np-posted-help" />
      <span class="help" id="np-posted-help">When the employer published it, if you know.</span>
    </div>
  </div>
</div>
