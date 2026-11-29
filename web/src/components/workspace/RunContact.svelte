<script lang="ts">
  import type { WatchState } from '../../lib/runwatch';

  /**
   * What a run screen says when its connection to the server is not live (WP12): never an
   * endless spinner. "Check status" only reads; it never starts or re-sends anything.
   */
  let { state, onCheck }: { state: WatchState; onCheck: () => void } = $props();
</script>

{#if state === 'reconnecting'}
  <p class="muted small" role="status" data-run-contact="reconnecting">Lost the connection to the CV Tailor server. Reconnecting…</p>
{:else if state === 'unreachable'}
  <div class="banner warn" role="alert" data-run-contact="unreachable">
    <span>The CV Tailor server is not answering, so this run's progress is unknown. It may still be running or may have finished; only the calls it made are charged.</span>
    <span class="banner-actions">
      <button class="linkbtn" data-act="run-check" onclick={onCheck}>Check status</button>
      <a class="linkbtn" href="#library">Open the Library</a>
    </span>
  </div>
{:else if state === 'lost'}
  <div class="banner warn" role="alert" data-run-contact="lost">
    <span>The server no longer knows this run (it was probably restarted). Anything the run saved is in the Library.</span>
    <span class="banner-actions"><a class="linkbtn" href="#library">Open the Library</a></span>
  </div>
{/if}
