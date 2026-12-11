<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { fitHeadline, fitNote, type Fit } from '../../lib/sheetfit';
  import { checks, freshness, tailoring } from '../../lib/reviewdata';
  import { tabKeys } from '../../lib/tabs';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';
  import {
    autoView,
    availableViews,
    documentWidth,
    hasLeaders,
    leaderPoints,
    LEAF_WIDTH,
    PAGE_MAX,
    pageScale,
    SHEET,
    sheetCount,
    type Box,
    type View,
    type Zone,
  } from '../../lib/zones';
  import { idOfToken, optionLabel, pagesHeadline, pdfToken } from '../../lib/revisions';
  import LetterSheet from './LetterSheet.svelte';
  import RevisionBanner from './RevisionBanner.svelte';
  import RenderBar from './RenderBar.svelte';
  import ReviewPanel from './ReviewPanel.svelte';
  import Versions from './Versions.svelte';
  import Sheet, { type Mark } from './Sheet.svelte';
  import SuggestionsList from './SuggestionsList.svelte';

  let { store, zone, workspaceWidth }: { store: WorkspaceStore; zone: Zone; workspaceWidth: number } = $props();

  type Side = 'additions' | 'checks' | 'tailoring' | 'profile';
  type Show = 'sheet' | 'pdf' | 'word';

  let side = $state<Side>('additions');
  let show = $state<Show>('sheet');
  let userView = $state<'auto' | View>('auto');
  /** The PDF version chosen while the server lists no revisions (an older server, or the mock). */
  let legacyVersion = $state('original');
  let folioTotal = $state(1);
  let benchWidth = $state(0);
  let bench: HTMLElement;
  let src: HTMLElement;
  let srcWidth = $state(0);
  let leaders = $state<{ number: number; points: string; solid: boolean; start: [number, number] }[]>([]);

  const detail = $derived(store.detail!);
  const fit = $derived(store.fit);
  const hasLetter = $derived(Boolean((detail.content as { cover_letter?: unknown })?.cover_letter));
  const avail = $derived(Math.max(0, documentWidth(zone, benchWidth, srcWidth)));
  const views = $derived(availableViews(avail, folioTotal, hasLetter));
  const auto = $derived(autoView(workspaceWidth, avail, folioTotal, hasLetter));
  const view = $derived<View>(userView !== 'auto' && views.includes(userView) ? userView : auto);
  const n = $derived(sheetCount(view, folioTotal));
  const k = $derived(pageScale(avail, n));
  const maxK = PAGE_MAX / SHEET.width;
  const capped = $derived(k >= maxK - 1e-4);
  const docMax = $derived(Math.ceil(n * LEAF_WIDTH * maxK + (n - 1) * SHEET.gap + 8));
  const viewNames: Record<View, string> = { single: 'Single page', spread: 'Spread', cvletter: 'CV + letter' };

  const marks = $derived<Mark[]>(
    store.cards
      .filter((c) => c.phase !== 'dismissed')
      .map((c) => ({
        number: c.number,
        anchor: store.anchor(c.number),
        solid: c.phase === 'incv',
        inserted: store.inserts.some((i) => i.claim === c.number) && (!store.showingRevision || store.blocks.some((b) => b.kind === 'bullet' && b.claim === c.number)),
      })),
  );

  const counts = $derived({
    additions: store.cards.filter((c) => !['dismissed', 'inprofile', 'incv', 'cvedit', 'cv-loading', 'cv-saving', 'undo-confirm', 'undoing'].includes(c.phase)).length,
    checks: checks(detail, fit).filter((c) => c.status !== 'Pass').length,
    tailoring: tailoring(detail).length,
    profile: freshness(detail).filter((f) => !['fresh', 'current', 'advisory'].includes(f.status)).length,
  });
  const tabs: { id: Side; label: string }[] = [
    { id: 'additions', label: 'Additions' },
    { id: 'checks', label: 'Checks' },
    { id: 'tailoring', label: 'Tailoring' },
    { id: 'profile', label: 'Profile changes' },
  ];

  /** The server lists the revisions: the PDF follows the version the workspace shows (the newest by default). */
  const listed = $derived(store.timeline.length > 0);
  const pdfVersion = $derived(listed ? pdfToken(store.shownEntry) : legacyVersion);
  /** The sheet keeps the original's type sizes for a revision, but the spare-line figures are the original's only. */
  const sheetFit = $derived<Fit | null>(fit && store.showingRevision ? { ...fit, linesSpare: null, perPage: [] } : fit);
  const pdfSrc = $derived(
    pdfVersion === 'original'
      ? fit ? store.artifactUrl(fit.pdf, true) : null
      : pdfVersion.startsWith('render:') ? renderPdfUrl(pdfVersion.slice(7)) : store.revisionUrl(pdfVersion),
  );
  /** The CV PDF of a re-rendered version (the one that is not the cover letter). */
  function renderPdfUrl(id: string): string | null {
    const names = store.edit.revisions.find((r) => r.id === id)?.artifacts ?? [];
    const name = names.find((n) => n.endsWith('.pdf') && !/cover_letter/i.test(n));
    return name ? store.renderRevisionUrl(id, name, true) : null;
  }

  /** Preview a saved version in the PDF view; null is the original draft. */
  function previewVersion(id: string | null): void {
    pickPdf(id === null ? 'original' : `render:${id}`);
    show = 'pdf';
  }
  function pickPdf(token: string): void {
    if (listed) store.select(idOfToken(token) ?? 'original');
    else legacyVersion = token;
  }
  const wordFiles = $derived((detail.artifacts ?? []).filter((a) => a.kind === 'docx'));
  /** The Word files of the version on show, offered before the original draft's. */
  const revisionWord = $derived.by(() => {
    const r = store.shownEntry;
    if (!r) return [] as { name: string; label: string; href: string }[];
    if (r.kind === 'claim') return [{ name: 'cv.docx', label: 'CV Word', href: store.claimFileUrl(r.id, 'Word') }];
    const names = store.edit.revisions.find((x) => x.id === r.id)?.artifacts ?? [];
    return names.filter((n) => n.endsWith('.docx')).map((n) => ({
      name: n, label: `${/cover_letter/i.test(n) ? 'Cover letter' : 'CV'} Word`, href: store.renderRevisionUrl(r.id, n),
    }));
  });

  // Pass/fail is announced only when it changes, not on load.
  let fitSpoken = $state('');
  let lastPass: boolean | null | undefined;
  $effect(() => {
    const pass = fit?.pass;
    if (lastPass !== undefined && pass !== lastPass && fit) fitSpoken = `${fitHeadline(fit)}. ${fitNote(fit)}.`;
    lastPass = pass;
  });

  function rel(r: DOMRect, base: DOMRect): Box {
    return { left: r.left - base.left, top: r.top - base.top, right: r.right - base.left, bottom: r.bottom - base.top };
  }

  /** Leaders from each card's balloon to its sheet mark, in bench coordinates. */
  function drawLeaders(): void {
    if (!bench || !src || !hasLeaders(zone) || side !== 'additions' || show !== 'sheet') {
      leaders = [];
      return;
    }
    const base = bench.getBoundingClientRect();
    const gutterEl = bench.querySelector<HTMLElement>('.gutter');
    const firstLeaf = bench.querySelector<HTMLElement>('.pages .leaf');
    if (!gutterEl || !firstLeaf) { leaders = []; return; }
    const gutter = rel(gutterEl.getBoundingClientRect(), base);
    const panelRight = src.getBoundingClientRect().right - base.left;
    const firstPage = rel(firstLeaf.getBoundingClientRect(), base);
    const out: typeof leaders = [];
    for (const m of marks) {
      const balloon = src.querySelector<HTMLElement>(`[data-balloon="${m.number}"]`);
      const mark = bench.querySelector<HTMLElement>(`.pages .leaf .cmark[data-claim="${m.number}"]`);
      if (!balloon || !mark) continue;
      const leaf = mark.closest<HTMLElement>('.leaf')!;
      const pts = leaderPoints(rel(balloon.getBoundingClientRect(), base), panelRight, gutter, rel(mark.getBoundingClientRect(), base), firstPage, rel(leaf.getBoundingClientRect(), base));
      out.push({ number: m.number, solid: m.solid, start: pts[0], points: pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ') });
    }
    leaders = out;
  }

  let frame = 0;
  function queueLeaders(): void {
    if (frame) return;
    frame = requestAnimationFrame(() => { frame = 0; drawLeaders(); });
  }

  $effect(() => {
    // Redraw after anything that moves a balloon or a mark.
    void store.cards; void zone; void side; void show; void view; void k; void folioTotal; void store.inserts;
    void tick().then(queueLeaders);
  });

  onMount(() => {
    const observer = new ResizeObserver(queueLeaders);
    observer.observe(bench);
    observer.observe(src);
    addEventListener('resize', queueLeaders);
    void document.fonts?.ready.then(queueLeaders);
    return () => {
      observer.disconnect();
      removeEventListener('resize', queueLeaders);
      if (frame) cancelAnimationFrame(frame);
    };
  });

  function selectSide(id: string): void {
    side = id as Side;
  }
</script>

<div class="bench" bind:this={bench} bind:clientWidth={benchWidth} data-zone={zone} data-view={view} data-capped={String(capped)}
  style={`--doc-max:${docMax}px`}>
  <svg class="leaders" aria-hidden="true" data-leaders>
    {#each leaders as l (l.number)}
      <polyline points={l.points} fill="none" stroke="var(--signal)" stroke-width="1" stroke-dasharray={l.solid ? undefined : '4 3'} data-leader={l.number} data-solid={String(l.solid)} />
      <circle cx={l.start[0]} cy={l.start[1]} r="2" fill="var(--signal)" />
    {/each}
  </svg>

  <aside class="src" id="claims" tabindex="-1" aria-label="Suggested additions and checks" bind:this={src} bind:offsetWidth={srcWidth}>
    {#if zone === 'four'}
      <h2 class="src-h">Suggested additions</h2>
      <div class="pane"><SuggestionsList {store} pageLimit={fit?.limit ?? null} /></div>
    {:else}
      <div class="tabs" role="tablist" aria-label="Review" use:tabKeys={selectSide}>
        {#each tabs as t (t.id)}
          <button role="tab" id={`rv-tab-${t.id}`} data-tab={t.id} aria-selected={side === t.id} aria-controls={`rv-panel-${t.id}`}
            tabindex={side === t.id ? 0 : -1} onclick={() => (side = t.id)}>
            {t.label}<span class="vh">,</span><span class="count">{counts[t.id]}</span>
          </button>
        {/each}
      </div>
      {#each tabs as t (t.id)}
        <div class="pane" role="tabpanel" id={`rv-panel-${t.id}`} aria-labelledby={`rv-tab-${t.id}`} hidden={side !== t.id}>
          {#if t.id === 'additions'}<SuggestionsList {store} pageLimit={fit?.limit ?? null} />
          {:else}<ReviewPanel which={t.id} {detail} {fit} {store} />{/if}
        </div>
      {/each}
    {/if}
  </aside>

  <div class="gutter" aria-hidden="true"></div>

  <div class="out">
    <div class="readout">
      {#if store.showingRevision && store.shownEntry}
        {@const rev = store.shownEntry}
        {#if rev.pages != null}
          <span class="big" class:over={fit?.limit != null && rev.pages > fit.limit} data-fit-headline>{pagesHeadline(rev.pages, fit?.limit ?? null)}</span>
          <span class="note" data-fit-note>Version {rev.number}. Spare lines are measured on the original draft only.</span>
        {:else}
          <span class="big" data-fit-headline>Not measured</span><span class="note" data-fit-note>Version {rev.number} has no page count saved.</span>
        {/if}
      {:else if fit}
        <span class="big" class:over={fit.pass === false} data-fit-headline>{fitHeadline(fit)}</span>
        <span class="note" data-fit-note>{fitNote(fit)}</span>
      {:else}
        <span class="big">Not measured</span><span class="note">The saved CV PDF has no layout data.</span>
      {/if}
      <div class="edits">
        <span class="field-inline"><span id="show-l">Show</span>
          <span class="seg" role="group" aria-labelledby="show-l">
            <button aria-pressed={show === 'sheet'} onclick={() => (show = 'sheet')}>Sheet</button>
            <button aria-pressed={show === 'pdf'} onclick={() => (show = 'pdf')}>PDF</button>
            <button aria-pressed={show === 'word'} onclick={() => (show = 'word')}>Word</button>
          </span>
        </span>
        {#if show === 'sheet'}
          <label class="field-inline">Layout
            <select bind:value={userView} aria-describedby="view-help">
              <option value="auto">Automatic ({viewNames[auto]})</option>
              {#each views as v (v)}<option value={v}>{viewNames[v]}</option>{/each}
            </select>
          </label>
          <span class="vh" id="view-help">Only layouts that fit this window are offered.</span>
        {:else if show === 'pdf' && (listed || store.revisions.length || store.edit.revisions.length)}
          <label class="field-inline">Version
            <select value={pdfVersion} onchange={(e) => pickPdf(e.currentTarget.value)} data-pdf-version>
              {#if listed}
                {#each store.timeline as r (r.id)}<option value={pdfToken(r)}>{optionLabel(store.timeline, r)}</option>{/each}
                <option value="original">Original draft</option>
              {:else}
                <option value="original">Original draft</option>
                {#each store.edit.revisions as r (r.id)}<option value={`render:${r.id}`}>{store.edit.versionLabel(r)}</option>{/each}
                {#each store.revisions as r (r.id)}<option value={r.id}>Revision with S{r.claim}</option>{/each}
              {/if}
            </select>
          </label>
        {/if}
      </div>
    </div>
    <p class="vh" aria-live="polite">{fitSpoken}</p>

    <RevisionBanner {store} />

    {#if store.canRerender}
      <RenderBar {store} onpreview={previewVersion} />
      <Versions {store} onpreview={previewVersion} />
    {/if}

    {#if show === 'sheet'}
      {#if store.showingRevision && store.shownEntry}
        <p class="note muted">The sheet shows the wording saved in version {store.shownEntry.number}.{store.editable ? ' Select a bullet to edit it.' : ' It is read-only.'} Fit figures are measured on the rendered PDF.</p>
      {:else}
        <p class="note muted">The sheet shows the saved wording with each suggestion's place marked. Select a bullet to edit it. Fit figures are measured on the rendered PDF.</p>
      {/if}
      <div class="pages" data-view={view} style={`--k:${k}`}>
        <Sheet blocks={store.blocks} fit={sheetFit} {marks} {k} maxPages={view === 'single' ? 99 : 2} bind:folioTotal onlaidout={queueLeaders} edit={store.editable ? store.edit : undefined} />
        {#if view === 'cvletter'}<LetterSheet content={store.viewContent} snapshot={store.viewSnapshot} {k} edit={store.editable ? store.edit : undefined} />{/if}
      </div>
    {:else if show === 'pdf'}
      {#if pdfSrc}
        <div class="pdf-frame" style={`width:${Math.min(avail - 8, PAGE_MAX)}px; height:${Math.round(Math.min(avail - 8, PAGE_MAX) * 1.414)}px`}>
          <iframe title="CV PDF preview" src={pdfSrc}></iframe>
        </div>
        <p class="note"><a href={pdfSrc} target="_blank" rel="noopener">Open the PDF in a new tab</a></p>
      {:else}
        <p class="muted">No CV PDF is saved with this application.</p>
      {/if}
    {:else}
      <div class="word-view">
        <p>Browsers cannot show Word files. Download one to open it in Word or LibreOffice.</p>
        {#if store.shownEntry}
          <p class="muted small" data-word-revision><b>Version {store.shownEntry.number}{store.shownEntry.id === store.timeline[0]?.id ? ' (latest)' : ''}</b></p>
          <ul class="files" data-word-revision-files>
            {#each revisionWord as f (f.name)}<li><a href={f.href} download={f.name}>{f.label}</a></li>{/each}
          </ul>
          {#if revisionWord.length === 0}<p class="muted">This version has no Word file.</p>{/if}
          <p class="muted small"><b>Original draft</b></p>
        {/if}
        <ul class="files">
          {#each wordFiles as f (f.name)}<li><a href={store.artifactUrl(f.name)} download>{f.label}</a> <span class="num muted">{f.size_kb} KB</span></li>{/each}
        </ul>
        {#if wordFiles.length === 0}<p class="muted">No Word file is saved with this application.</p>{/if}
        {#if store.timeline.length > 0}<p class="muted small">Every version is also copied into the Revisions folder beside this application's documents.</p>{/if}
        <p class="muted small">Word pagination is checked with LibreOffice from Settings; Word and PDF page breaks can differ.</p>
      </div>
    {/if}
  </div>

  {#if zone === 'four'}
    <aside class="inspector" aria-label="Inspector">
      <section class="insp-sec"><h2>Checks</h2><div class="pane"><ReviewPanel which="checks" {detail} {fit} compact {store} /></div></section>
      <section class="insp-sec"><h2>Tailoring: how this CV differs from your profile</h2><div class="pane"><ReviewPanel which="tailoring" {detail} {fit} compact /></div></section>
      <section class="insp-sec"><h2>Profile changes</h2><div class="pane"><ReviewPanel which="profile" {detail} {fit} compact {store} /></div></section>
      <section class="insp-sec"><h2>Cost and model</h2><div class="pane"><ReviewPanel which="cost" {detail} {fit} compact /></div></section>
    </aside>
  {/if}
</div>
