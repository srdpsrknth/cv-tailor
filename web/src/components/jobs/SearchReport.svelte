<script lang="ts">
  import type { JobSearchPage } from '../../api/generated';
  import { boardSummary, boardsNeedingAttention, funnelRows, hiddenReasons, tone } from '../../lib/jobs';

  /** What the search read and what it left out (R4, R6): per-board status and the funnel. */
  let { page }: { page: JobSearchPage } = $props();

  const attention = $derived(boardsNeedingAttention(page.boards));
  const hidden = $derived(hiddenReasons(page.funnel));
</script>

<div class="jobs-report">
  {#if page.cancelled}
    <div class="banner warn" role="note"><span><b>Search cancelled.</b> These results come only from the boards read before you cancelled. Search again for the full list.</span></div>
  {/if}
  {#if attention.length}
    <div class="banner warn" role="note" data-testid="board-problems">
      <div>
        <b>{attention.length === 1 ? 'One board was not fully read.' : `${attention.length} boards were not fully read.`}</b>
        Results come from the other boards.
        <ul>
          {#each attention as board (board.source_id)}
            <li><b>{board.label}</b>: {board.state_label}{board.message ? `. ${board.message}` : ''}</li>
          {/each}
        </ul>
      </div>
    </div>
  {/if}

  {#if page.link_cards.length}
    <div class="jobs-links">
      <h3>Careers pages to check yourself</h3>
      <ul>
        {#each page.link_cards as card (card.source_id)}
          <li><a href={card.url} target="_blank" rel="noopener noreferrer">{card.label}<span class="vh"> careers page (opens in a new tab)</span></a></li>
        {/each}
      </ul>
    </div>
  {/if}

  <details class="jobs-funnel" data-testid="funnel">
    <summary>How {page.funnel.normalized} postings became {page.funnel.ranked} results · {boardSummary(page.boards) || 'no boards read'}</summary>
    <div class="jobs-funnel-body">
      <div>
        <h3>Boards</h3>
        {#if page.boards.length}
          <ul class="jobs-board-list">
            {#each page.boards as board (board.source_id)}
              <li>
                <span class="jobs-board-name">{board.label} <span class="muted small">{board.family_name}</span></span>
                <span class="chip {tone(board.tone)}">{board.state_label}</span>
                <span class="muted small">{board.jobs} {board.jobs === 1 ? 'posting' : 'postings'}</span>
                {#if board.health?.failing}
                  <span class="jobs-health-line small"><span class="chip {tone(board.health.tone)}">{board.health.label}</span> {board.health.fix_hint ?? ''}</span>
                {/if}
              </li>
            {/each}
          </ul>
        {:else}
          <p class="muted">No board was read.</p>
        {/if}
      </div>
      <div>
        <h3>Funnel</h3>
        <dl class="jobs-counts">
          {#each funnelRows(page.funnel) as row (row.label)}
            <dt>{row.label}</dt><dd>{row.value}</dd>
          {/each}
        </dl>
        <h3>Left out, by reason</h3>
        {#if hidden.length}
          <dl class="jobs-counts">
            {#each hidden as row (row.label)}
              <dt>{row.label}</dt><dd>{row.count}</dd>
            {/each}
          </dl>
        {:else}
          <p class="muted">Nothing was left out by a filter.</p>
        {/if}
      </div>
    </div>
  </details>

  {#if page.notes.length}
    <ul class="jobs-notes">{#each page.notes as note}<li>{note}</li>{/each}</ul>
  {/if}
</div>
