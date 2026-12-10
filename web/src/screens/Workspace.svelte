<script lang="ts">
  import { getContext, onMount, tick } from 'svelte';
  import type { EditApi } from '../api/edit';
  import type { AnswersApi } from '../api/answers';
  import type { LibraryApi, WorkspaceApi } from '../api/types';
  import AnswersView from '../components/answers/AnswersView.svelte';
  import Bench from '../components/workspace/Bench.svelte';
  import DraftCv from '../components/workspace/DraftCv.svelte';
  import DraftLetter from '../components/workspace/DraftLetter.svelte';
  import LetterSheet from '../components/workspace/LetterSheet.svelte';
  import RevisionBanner from '../components/workspace/RevisionBanner.svelte';
  import StageControl from '../components/workspace/StageControl.svelte';
  import RenderBar from '../components/workspace/RenderBar.svelte';
  import ReviewPanel from '../components/workspace/ReviewPanel.svelte';
  import Versions from '../components/workspace/Versions.svelte';
  import SyncConflicts from '../components/sync/SyncConflicts.svelte';
  import type { SyncConflictResolved } from '../api/generated';
  import type { ConflictChoice } from '../lib/conflicts';
  import type { CandidateStore } from '../lib/candidate.svelte';
  import { screenCommands } from '../lib/commands.svelte';
  import type { Command } from '../lib/palette';
  import { keyEvent } from '../lib/suggestions';
  import { cost, dateLabel, postingSource, usd } from '../lib/reviewdata';
  import { letterChanged } from '../lib/revisions';
  import { wordCount } from '../lib/edits';
  import { workspaceHref } from '../lib/routes';
  import { tabKeys } from '../lib/tabs';
  import { WorkspaceStore } from '../lib/workspace.svelte';
  import { pageScale, zoneFor } from '../lib/zones';

  let { api, profileId, jobId }: { api: WorkspaceApi & EditApi & AnswersApi & LibraryApi; profileId: string; jobId: string } = $props();

  const candidates = getContext<CandidateStore>('candidates');
  // The screen is keyed on candidate and job, so these never change for one store.
  // svelte-ignore state_referenced_locally
  const store = new WorkspaceStore(api, profileId, jobId);

  type Doc = 'cv' | 'letter' | 'answers' | 'cost';
  let doc = $state<Doc>('cv');
  let answersOpened = $state(false);
  $effect(() => { if (doc === 'answers') answersOpened = true; });
  let width = $state(0);
  let letterWidth = $state(0);
  const zone = $derived(zoneFor(width));
  const detail = $derived(store.detail);
  const docs: { id: Doc; label: string }[] = [
    { id: 'cv', label: 'CV' },
    { id: 'letter', label: 'Cover letter' },
    { id: 'answers', label: 'Portal answers' },
    { id: 'cost', label: 'Cost and model' },
  ];

  const title = $derived(detail ? `${detail.title}${detail.company ? ` at ${detail.company}` : ''}` : 'Application');
  const provenance = $derived.by(() => {
    if (!detail) return '';
    const parts = [`Generated ${dateLabel(detail.created_at)}${detail.date_source === 'recorded' ? '' : ' (folder date)'}`];
    if (detail.run_type) parts.push(detail.run_type.toLowerCase());
    parts.push(`${store.claims.length} suggested ${store.claims.length === 1 ? 'addition' : 'additions'}`);
    return `${parts.join(' · ')}.`;
  });
  // A legacy application saved for portal answers only: it has no CV yet (WP12).
  const answersOnly = $derived(detail?.status === 'Answers only');
  /** The run kept the valid CV when its cover letter failed; the letter can be drafted on its own. */
  const cvOnly = $derived(detail?.status === 'CV only');
  const source = $derived(detail ? postingSource(detail.posting_provenance) : null);
  const answersFrom = $derived(detail?.links?.answers_from?.job_id ?? null);
  const letter = $derived((store.viewContent as { cover_letter?: { paragraphs?: string[] } } | undefined)?.cover_letter);
  /** The letter on show is a revision's, with different text: its word count is counted here, the original's is the server's. */
  const letterWords = $derived(
    store.showingRevision && letterChanged(detail?.content, store.viewContent)
      ? (letter?.paragraphs ?? []).reduce((sum, p) => sum + wordCount(p), 0)
      : (detail?.letter_words ?? null),
  );
  const money = $derived(detail ? cost(detail) : null);

  // --- command palette: the suggestion actions (ACCEPTANCE.md "Shortcuts") ----------------
  // They act on the suggestion that last had focus, else the first one still to review.
  let activeClaim = $state<number | null>(null);
  function claimTarget(): number | null {
    const cards = store.cards;
    if (activeClaim !== null && cards.some((c) => c.number === activeClaim)) return activeClaim;
    return (cards.find((c) => c.phase === 'pending') ?? cards[0])?.number ?? null;
  }
  async function focusClaim(number: number | null): Promise<void> {
    doc = 'cv';
    await tick();
    const card = number === null ? null : document.querySelector<HTMLElement>(`article.claim[data-number="${number}"]`);
    (card ?? document.getElementById('claims'))?.focus();
  }
  function moveClaim(step: number): void {
    const cards = store.cards;
    const at = cards.findIndex((c) => c.number === claimTarget());
    const next = cards[Math.min(cards.length - 1, Math.max(0, at + step))];
    if (next) activeClaim = next.number;
    void focusClaim(next?.number ?? null);
  }
  function actOn(number: number, key: string): void {
    const event = keyEvent(store.card(number).phase, key);
    if (!event) return;
    void focusClaim(number).then(() => store.dispatch(number, event));
  }
  function suggestionCommands(): Command[] {
    if (!detail || answersOnly || store.cards.length === 0) return [];
    const n = claimTarget();
    if (n === null) return [];
    const phase = store.card(n).phase;
    const commands: Command[] = [
      { id: 'sg-go', label: 'Go to suggested additions', keywords: 'claims review', run: () => void focusClaim(n) },
      { id: 'sg-next', label: 'Next suggested addition', keywords: 'claim down', hint: 'J', run: () => moveClaim(1) },
      { id: 'sg-prev', label: 'Previous suggested addition', keywords: 'claim up previous claim', hint: 'K', run: () => moveClaim(-1) },
    ];
    const can = (key: string) => keyEvent(phase, key) !== null;
    if (can('a')) commands.push({ id: 'sg-add', label: `Mark S${n} true and add to profile`, keywords: 'accept claim', hint: 'A', run: () => actOn(n, 'a') });
    if (can('e')) commands.push({ id: 'sg-edit', label: `Edit the wording of S${n}`, keywords: 'claim', hint: 'E', run: () => actOn(n, 'e') });
    if (can('d')) commands.push({ id: 'sg-dismiss', label: `Dismiss S${n}`, keywords: 'reject claim suggestion', hint: 'D', run: () => actOn(n, 'd') });
    if (can('u')) {
      const label = phase === 'dismissed' ? `Restore S${n}` : `Undo adding S${n} to the profile`;
      commands.push({ id: 'sg-undo', label, keywords: 'restore undo claim', hint: 'U', run: () => actOn(n, 'u') });
    }
    return commands;
  }

  onMount(() => {
    // An "Answers only" application has no CV or letter yet: it opens on the portal answers (WP9),
    // and its CV and Cover letter tabs offer to draft them (WP12).
    void store.load().then(() => { if (store.detail?.status === 'Answers only') doc = 'answers'; });
    const forgetCommands = screenCommands.provide(suggestionCommands);
    // Unsaved wording in an open editor makes a candidate switch ask first (ADR 0022).
    const forgetDirty = candidates.registerDirtyCheck(() =>
      store.edit.dirty || store.edit.active !== null ||
      store.cards.some((c) => (c.phase === 'editing' && c.draft !== c.wording) || (c.phase === 'cvedit' && c.cvDraft !== c.wording)),
    );
    return () => { forgetCommands(); forgetDirty(); };
  });

  function noteClaim(event: FocusEvent): void {
    const card = (event.target as Element | null)?.closest<HTMLElement>('article.claim[data-number]');
    if (card) activeClaim = Number(card.dataset.number);
  }

  /** After a sync conflict is settled: the server's remaining list, and the files again when the other version was kept. */
  function conflictResolved(result: SyncConflictResolved, choice: ConflictChoice): void {
    if (store.detail) store.detail = { ...store.detail, conflicts: result.conflicts };
    if (choice.keep === 'copy') void store.load();
  }
  const conflictBlocked = $derived(store.edit.dirty ? 'Save or discard your unsaved edits before choosing a version.' : null);

  function skipToClaims(event: Event): void {
    event.preventDefault();
    if (doc !== 'cv') doc = 'cv';
    queueMicrotask(() => document.getElementById('claims')?.focus());
  }
</script>

<section class="view ws" aria-labelledby="screen-title" bind:clientWidth={width} data-zone={zone}>
  <a class="skip inline-skip" href="#claims" onclick={skipToClaims}>Skip to suggested additions</a>
  <div class="wshead">
    <div>
      <div class="crumb"><a href="#library">Library</a> / {detail?.company || jobId}</div>
      <h1 id="screen-title" tabindex="-1">{title}</h1>
      {#if provenance && !answersOnly}<p class="sub">{provenance}</p>{/if}
      {#if answersOnly}<p class="sub">Saved for portal answers only. It has no CV or cover letter yet.</p>{/if}
      {#if cvOnly}<p class="sub" data-cv-only>The CV is ready. The cover letter could not be drafted; <button class="linkbtn" onclick={() => { doc = 'letter'; void Promise.resolve().then(() => document.getElementById('doc-tab-letter')?.focus()); }}>draft it from the Letter tab</button>.</p>{/if}
      {#if source}<p class="sub ws-source" data-provenance>{source}</p>{/if}
      {#if answersFrom}<p class="sub">Portal answers copied from <a href={workspaceHref(answersFrom)}>the answers-only application for this posting</a>, which is kept as it was.</p>{/if}
    </div>
    <div class="tools">
      {#if detail}<StageControl {api} {profileId} {jobId} initial={detail.stage} />{/if}
      <div class="seg doc-switch" role="tablist" aria-label="Document" use:tabKeys={(id: string) => (doc = id as Doc)}>
        {#each docs as d (d.id)}
          <button role="tab" id={`doc-tab-${d.id}`} data-tab={d.id} aria-selected={doc === d.id} aria-controls={`doc-panel-${d.id}`}
            tabindex={doc === d.id ? 0 : -1} onclick={() => (doc = d.id)}>{d.label}</button>
        {/each}
      </div>
    </div>
  </div>

  {#if detail}
    <SyncConflicts conflicts={detail.conflicts ?? []} blocked={conflictBlocked} onresolved={conflictResolved}
                   resolve={(choice) => api.resolveApplicationConflict(profileId, jobId, choice)} />
  {/if}

  {#if store.loading}
    <p class="muted" role="status">Loading the application</p>
  {:else if store.loadError || !detail}
    <div class="banner warn" role="alert">
      <span>This application could not be opened. {store.loadError} Nothing was changed.</span>
      <span class="banner-actions"><button class="linkbtn" onclick={() => store.load()}>Try again</button><a class="linkbtn" href="#library">Back to the library</a></span>
    </div>
  {:else}
    <div id="doc-panel-cv" role="tabpanel" aria-labelledby="doc-tab-cv" hidden={doc !== 'cv'} onfocusin={noteClaim}>
      {#if answersOnly}
        <DraftCv {store} shown={doc === 'cv'} />
      {:else}
        <Bench {store} {zone} workspaceWidth={width} />
      {/if}
    </div>

    <div id="doc-panel-letter" role="tabpanel" aria-labelledby="doc-tab-letter" hidden={doc !== 'letter'}>
      {#if doc === 'letter' && answersOnly}
        <div class="draftcv empty-state">
          <h2>No cover letter for this application yet</h2>
          <p>The cover letter is drafted together with the CV.</p>
          <p><button class="btn" onclick={() => { doc = 'cv'; void Promise.resolve().then(() => document.getElementById('doc-tab-cv')?.focus()); }}>Go to the CV tab</button></p>
        </div>
      {:else if cvOnly}
        <DraftLetter {store} shown={doc === 'letter'} />
      {:else if doc === 'letter'}
        <div class="single">
          <aside class="rules">
            <h2>Letter</h2>
            <ul class="checks">
              <li><svg width="16" height="16" aria-hidden="true"><rect x="2" y="2" width="12" height="12" fill="none" stroke="var(--ctl)" stroke-width="1.5"/></svg>
                <div><div class="t"><span class="st-word">Counted:</span> <span class="num">{letterWords ?? 'Not counted'}</span> body words</div><div class="d">{letter?.paragraphs?.length ?? 0} paragraphs, counted by the server from the saved letter.</div></div></li>
            </ul>
            <p class="muted small">Select a paragraph to edit it. The letter's word target covers all four paragraphs together.</p>
          </aside>
          <div class="out" bind:clientWidth={letterWidth}>
            <div class="readout"><span class="big">Cover letter</span><span class="note">{letter?.paragraphs?.length ?? 0} paragraphs, {letterWords ?? 'uncounted'} words</span></div>
            <RevisionBanner {store} subject="letter" />
            {#if store.canRerender && letter}
              <RenderBar {store} />
              <Versions {store} />
            {/if}
            {#if letter}
              <div class="pages"><LetterSheet content={store.viewContent} snapshot={store.viewSnapshot} k={pageScale(letterWidth, 1)} edit={store.editable ? store.edit : undefined} /></div>
            {:else}
              <p class="muted">No cover letter is saved with this application.</p>
            {/if}
          </div>
        </div>
      {/if}
    </div>

    <div id="doc-panel-answers" role="tabpanel" aria-labelledby="doc-tab-answers" hidden={doc !== 'answers'}>
      <!-- Mounted on first visit and kept, so unsaved answers survive a tab switch (WP9). -->
      {#if answersOpened}<AnswersView {api} {profileId} {jobId} />{/if}
    </div>

    <div id="doc-panel-cost" role="tabpanel" aria-labelledby="doc-tab-cost" hidden={doc !== 'cost'}>
      {#if doc === 'cost' && money}
        <div class="readonly-doc details">
          <p class="muted lede">Each model call recorded for this run. Costs are the run's own record, never recomputed here.</p>
          <div class="tbl-wrap"><table>
            <thead><tr><th>Step</th><th class="n">Cost</th></tr></thead>
            <tbody>{#each money.calls as c, i (i)}<tr><td>{c.step}</td><td class="n">{usd(c.cost)}</td></tr>{/each}</tbody>
            <tfoot><tr><td>Total</td><td class="n">{usd(money.total)}</td></tr></tfoot>
          </table></div>
          <section class="insp-sec"><h2>Model</h2><div class="pane"><ReviewPanel which="cost" {detail} fit={store.fit} /></div></section>
        </div>
      {/if}
    </div>
  {/if}
</section>
