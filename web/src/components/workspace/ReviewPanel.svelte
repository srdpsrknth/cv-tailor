<script lang="ts">
  import type { ApplicationDetail } from '../../api/generated';
  import { checks, cost, dateLabel, freshness, tailoring, usd } from '../../lib/reviewdata';
  import type { Fit } from '../../lib/sheetfit';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';
  import LayoutPreview from './LayoutPreview.svelte';
  import Regenerate from './Regenerate.svelte';

  /** One read-only review view. Shown as a tab panel, or as an Inspector section at ≥1600px. */
  let { which, detail, fit, compact = false, store }: { which: 'checks' | 'tailoring' | 'profile' | 'cost'; detail: ApplicationDetail; fit: Fit | null; compact?: boolean; store?: WorkspaceStore } = $props();

  const list = $derived(which === 'checks' ? checks(detail, fit) : []);
  const changes = $derived(which === 'tailoring' ? tailoring(detail) : []);
  const fresh = $derived(which === 'profile' ? freshness(detail) : []);
  const money = $derived(which === 'cost' ? cost(detail) : null);
  const explanation = $derived(Object.entries(detail.explanation ?? {}));
  const icon = (status: string) => (status === 'Pass' ? 'ok' : status === 'Warning' || status === 'Problem' ? 'warn' : 'none');
</script>

{#if which === 'checks'}
  <ul class="checks">
    {#each list as c, i (i)}
      <li>
        {#if icon(c.status) === 'ok'}<svg width="16" height="16" aria-hidden="true"><circle cx="8" cy="8" r="6" fill="var(--ok)"/></svg>
        {:else if icon(c.status) === 'warn'}<svg width="16" height="16" aria-hidden="true"><path d="M8 2 15 14H1z" fill="var(--warn)"/></svg>
        {:else}<svg width="16" height="16" aria-hidden="true"><rect x="2" y="2" width="12" height="12" fill="none" stroke="var(--ctl)" stroke-width="1.5"/></svg>{/if}
        <div><div class="t"><span class="st-word" class:warn={c.status !== 'Pass'}>{c.status}:</span> {c.title}</div><div class="d">{c.detail}</div></div>
      </li>
    {/each}
  </ul>
  {#if store && detail.content?.cv && detail.snapshot && Object.keys(detail.snapshot).length}<LayoutPreview {store} />{/if}
{:else if which === 'tailoring'}
  <p class="muted small">Compared with the profile this draft was made from. Facts are unchanged; wording and order differ.</p>
  {#if changes.length === 0}<p class="muted small">No differences were recorded for this draft.</p>{/if}
  {#each changes as c, i (i)}
    <div class="change">
      <span class="k">{c.kind}, {c.section}</span>
      {#if c.before}<div><del>{c.before}</del></div>{/if}
      {#if c.after}<div><ins>{c.after}</ins></div>{/if}
    </div>
  {/each}
  {#if !compact}
    {#each explanation as [key, text] (key)}<div class="change"><span class="k">Why: {key.replace(/_/g, ' ')}</span><div>{text}</div></div>{/each}
  {/if}
{:else if which === 'profile'}
  <div class="fresh">
    <p>Whether each saved document still matches the content it was rendered from.</p>
    <ul class="checks">
      {#each fresh as f (f.name)}
        <li>
          <svg width="16" height="16" aria-hidden="true"><rect x="2" y="2" width="12" height="12" fill="none" stroke="var(--ctl)" stroke-width="1.5"/></svg>
          <div><div class="t"><span class="st-word">{f.status === 'fresh' || f.status === 'current' ? 'Current' : f.status === 'stale' ? 'Changed' : f.status === 'advisory' ? 'Other app version' : 'Not recorded'}:</span> <span class="num">{f.name}</span></div><div class="d">{f.reasons.join('; ') || 'Matches its source.'}</div></div>
        </li>
      {/each}
    </ul>
    {#if store}<Regenerate {store} />{/if}
  </div>
{:else if money}
  <table class="mini">
    <tbody>
      {#each money.calls as c, i (i)}<tr><td>{c.step}</td><td class="n">{usd(c.cost)}</td></tr>{/each}
    </tbody>
    <tfoot><tr><td>This run</td><td class="n">{usd(money.total)}</td></tr></tfoot>
  </table>
  <dl class="facts">
    <dt>Made</dt><dd>{dateLabel(money.created)}, {money.runType.toLowerCase() || 'run type not recorded'}</dd>
    {#each money.models as [doc, model] (doc)}<dt>{doc}</dt><dd class="num">{model}</dd>{/each}
  </dl>
{/if}
