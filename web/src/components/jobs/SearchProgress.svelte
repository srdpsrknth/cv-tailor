<script lang="ts">
  import { progressLabel, tone, type Progress } from '../../lib/jobs';

  /** A running search (R7): each board's state as it reports, and Cancel. */
  let {
    progress,
    cancelling,
    connection,
    oncancel,
    oncheck,
  }: {
    progress: Progress;
    cancelling: boolean;
    connection: string;
    oncancel: () => void;
    oncheck: () => void;
  } = $props();
</script>

<section class="jobs-progress" aria-labelledby="jobs-progress-h">
  <div class="jobs-progress-head">
    <h2 id="jobs-progress-h" tabindex="-1">Searching</h2>
    <button type="button" class="btn" onclick={oncancel} disabled={cancelling}>{cancelling ? 'Cancelling' : 'Cancel search'}</button>
  </div>
  <progress max={progress.total || 1} value={progress.done} aria-labelledby="jobs-progress-h" aria-describedby="jobs-progress-text"></progress>
  <p id="jobs-progress-text" class="muted">{progressLabel(progress)}{cancelling ? '. Stopping after the requests already sent.' : ''}</p>
  {#if connection === 'reconnecting'}
    <p class="muted small" role="status">The connection dropped. Reconnecting to the search.</p>
  {:else if connection === 'unreachable'}
    <div class="banner warn" role="alert"><span>The server does not answer. The search may still be running.</span><button class="linkbtn" onclick={oncheck}>Check again</button></div>
  {/if}
  {#if progress.boards.length}
    <ul class="jobs-board-list">
      {#each progress.boards as board (board.source_id)}
        <li>
          <span class="jobs-board-name">{board.label} <span class="muted small">{board.family_name}</span></span>
          {#if board.status}
            <span class="chip {tone(board.status.tone)}">{board.status.state_label}</span>
          {:else}
            <span class="muted small">Waiting</span>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>
