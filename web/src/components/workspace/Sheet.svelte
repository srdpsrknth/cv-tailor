<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { keepsWithNext, type Block } from '../../lib/cvsheet';
  import type { EditSession } from '../../lib/edits.svelte';
  import type { Fit } from '../../lib/sheetfit';
  import { SHEET } from '../../lib/zones';
  import EditableItem from './EditableItem.svelte';

  export interface Mark {
    number: number;
    anchor: string;
    /** Approved into a CV revision: drawn solid. */
    solid: boolean;
    /** The approved wording is drawn in this sheet, so the mark sits on that wording. */
    inserted: boolean;
  }

  /**
   * The CV drawn as fixed-size sheets (600 × 849 CSS px, A4 at 1pt ≈ 1px), scaled as a whole by
   * `k`. The internal layout never changes with the window, so line breaks are identical at every
   * width. Type size, line pitch and the spare band come from the PDF's measured layout (`fit`).
   */
  let {
    blocks,
    fit,
    marks,
    k,
    maxPages = 99,
    folioTotal = $bindable(1),
    onlaidout,
    edit,
  }: {
    blocks: Block[];
    fit: Fit | null;
    marks: Mark[];
    k: number;
    maxPages?: number;
    folioTotal?: number;
    onlaidout?: () => void;
    /** Manual editing (WP7). Without it the sheet is read-only. */
    edit?: EditSession;
  } = $props();

  const PX_PER_PT = SHEET.width / 595.276;
  const bodyPx = $derived((fit?.bodySizePt ?? 10.5) * PX_PER_PT);
  const pitchPx = $derived((fit?.leadingPt ?? 12.6) * PX_PER_PT);
  const padPx = (15 / 25.4) * 72 * PX_PER_PT;
  const bodyHeight = SHEET.height - 2 * padPx;
  const linesPerPage = $derived(Math.floor(bodyHeight / pitchPx));

  let measure: HTMLElement;
  let pages = $state<number[][]>([]);

  async function paginate(): Promise<void> {
    await tick();
    if (!measure) return;
    const children = [...measure.children] as HTMLElement[];
    const tops = children.map((c) => c.offsetTop);
    const bottoms = children.map((c) => c.offsetTop + c.offsetHeight);
    const out: number[][] = [];
    let start = 0;
    while (start < children.length) {
      let end = start;
      while (end < children.length && bottoms[end] - tops[start] <= bodyHeight) end += 1;
      if (end === start) end = start + 1; // a block taller than a page still moves on
      // Keep headings and role lines with what follows them.
      while (end < children.length && end - 1 > start && keepsWithNext(blocks[end - 1])) end -= 1;
      out.push(Array.from({ length: end - start }, (_, i) => start + i));
      start = end;
    }
    pages = out.length ? out : [[]];
    folioTotal = pages.length;
    await tick();
    onlaidout?.();
  }

  $effect(() => {
    // Re-measure when the content or the measured type changes, never on resize.
    void blocks;
    void bodyPx;
    void pitchPx;
    void paginate();
  });

  onMount(() => {
    void document.fonts?.ready.then(() => paginate());
  });

  const marksAt = (anchor: string | undefined) => (anchor ? marks.filter((m) => m.anchor === anchor && !m.inserted) : []);
  const solidFor = (claim: number | undefined) => (claim ? marks.filter((m) => m.number === claim && m.inserted) : []);

  const spareLines = $derived(fit?.pass && fit.linesSpare !== null ? fit.linesSpare : 0);
  const spareTailPx = $derived(fit?.perPage.length ? fit.perPage[fit.perPage.length - 1].blankTailPt * PX_PER_PT : 0);
  const visiblePages = $derived(pages.slice(0, maxPages));
</script>

{#snippet blockView(b: Block, live: boolean)}
  {#if b.kind === 'name'}<div class="cv-name">{b.text}</div>
  {:else if b.kind === 'contact'}<div class="cv-contact">{b.text}</div>
  {:else if b.kind === 'para'}<div class="cv-p">{b.text}</div>
  {:else if b.kind === 'heading'}<div class="cv-h">{b.text}</div>
  {:else if b.kind === 'role'}
    <div class="cv-role" data-anchor={b.anchor}><span>{b.title}</span><span>{b.meta}</span>{@render markList(marksAt(b.anchor))}</div>
  {:else if b.kind === 'label'}
    <div class="cv-label" data-anchor={b.anchor}>{b.text}{@render markList(marksAt(b.anchor))}</div>
  {:else if b.kind === 'bullet'}
    {#if live && edit && b.edit}
      <EditableItem session={edit} key={b.edit.key} text={b.text} original={b.edit.original} cls={b.claim !== undefined ? 'cv-b rev' : 'cv-b'}>{b.text}{@render markList(solidFor(b.claim))}</EditableItem>
    {:else}
      <div class="cv-b" class:rev={b.claim !== undefined}>{b.text}{@render markList(solidFor(b.claim))}</div>
    {/if}
  {:else if b.kind === 'line'}
    <div class="cv-sk" data-anchor={b.anchor}>{#if b.label}<b>{b.label}</b>{' '}{/if}{b.text}{#each b.added ?? [] as a}<span class="rev">, {a.text}</span>{/each}{@render markList([...marksAt(b.anchor), ...(b.added ?? []).flatMap((a) => solidFor(a.claim))])}</div>
  {/if}
{/snippet}

{#snippet markList(list: Mark[])}
  {#each list as m, i (m.number)}
    <span class="cmark" class:solid={m.solid} data-claim={m.number} style={`top:${i * 30 - 4}px`} aria-hidden="true">S{m.number}</span>
  {/each}
{/snippet}

<div class="sheet-vars" style={`--doc-px:${bodyPx}px; --pitch:${pitchPx}px; --pad:${padPx}px; --k:${k}`}>
  <!-- Off-screen copy at the fixed internal size, measured to paginate. -->
  <div class="measure-host" aria-hidden="true">
    <div class="sheet"><div class="body" bind:this={measure}>{#each blocks as b, i (i)}{@render blockView(b, false)}{/each}</div></div>
  </div>

  {#each visiblePages as page, p (p)}
    {@const last = p === pages.length - 1}
    <div class="leaf" data-page={p + 1}>
      <div class="unit">
        <section class="sheet" aria-label={`CV page ${p + 1} of ${pages.length}`}>
          <!-- `pages` lags `blocks` by one measure: skip an index the new blocks no longer have. -->
          <div class="body">{#each page as i (i)}{#if blocks[i]}{@render blockView(blocks[i], true)}{/if}{/each}</div>
          {#if last && spareLines > 0}
            <div class="spare" style={`height:${spareTailPx}px`} aria-hidden="true"><span>{spareLines} {spareLines === 1 ? 'line' : 'lines'} spare</span></div>
          {/if}
          <span class="folio">CV {p + 1} / {pages.length}</span>
        </section>
        <div class="ruler" aria-hidden="true">
          <span class="lbl" style={`top:${padPx - 7}px`}>{p === 0 ? 'line 1' : `page ${p + 1}`}</span>
          <span class="lbl" style={`top:${padPx + linesPerPage * pitchPx - 14}px`}>{linesPerPage}</span>
          {#if fit?.limit === p + 1}
            <span class="lim" style={`top:${SHEET.height - padPx}px`}></span>
            <span class="lbl" style={`top:${SHEET.height - padPx + 4}px`}>limit</span>
          {/if}
          {#if last && spareLines > 0}
            <span class="sp" style={`top:${SHEET.height - padPx - spareTailPx}px;height:${spareTailPx}px`}></span>
            <span class="lbl spare-lbl" style={`top:${SHEET.height - padPx - spareTailPx - 16}px`}>{spareLines} spare</span>
          {/if}
        </div>
      </div>
    </div>
  {/each}
</div>
