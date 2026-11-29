<script lang="ts">
  import { getContext, onMount } from 'svelte';
  import type { EditApi } from '../api/edit';
  import type { WorkspaceApi } from '../api/types';
  import Bench from '../components/workspace/Bench.svelte';
  import LetterSheet from '../components/workspace/LetterSheet.svelte';
  import RenderBar from '../components/workspace/RenderBar.svelte';
  import ReviewPanel from '../components/workspace/ReviewPanel.svelte';
  import Versions from '../components/workspace/Versions.svelte';
  import type { CandidateStore } from '../lib/candidate.svelte';
  import { cost, dateLabel, usd } from '../lib/reviewdata';
  import { tabKeys } from '../lib/tabs';
  import { WorkspaceStore } from '../lib/workspace.svelte';
  import { pageScale, zoneFor } from '../lib/zones';

  let { api, profileId, jobId }: { api: WorkspaceApi & EditApi; profileId: string; jobId: string } = $props();

  const candidates = getContext<CandidateStore>('candidates');
  // The screen is keyed on candidate and job, so these never change for one store.
  // svelte-ignore state_referenced_locally
  const store = new WorkspaceStore(api, profileId, jobId);

  type Doc = 'cv' | 'letter' | 'answers' | 'cost';
  let doc = $state<Doc>('cv');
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
  const letter = $derived((detail?.content as { cover_letter?: { paragraphs?: string[] } } | undefined)?.cover_letter);
  const money = $derived(detail ? cost(detail) : null);

  onMount(() => {
    void store.load();
    // Unsaved wording in an open editor makes a candidate switch ask first (ADR 0022).
    return candidates.registerDirtyCheck(() =>
      store.edit.dirty || store.edit.active !== null ||
      store.cards.some((c) => (c.phase === 'editing' && c.draft !== c.wording) || (c.phase === 'cvedit' && c.cvDraft !== c.wording)),
    );
  });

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
      {#if provenance}<p class="sub">{provenance}</p>{/if}
    </div>
    <div class="tools">
      <div class="seg doc-switch" role="tablist" aria-label="Document" use:tabKeys={(id: string) => (doc = id as Doc)}>
        {#each docs as d (d.id)}
          <button role="tab" id={`doc-tab-${d.id}`} data-tab={d.id} aria-selected={doc === d.id} aria-controls={`doc-panel-${d.id}`}
            tabindex={doc === d.id ? 0 : -1} onclick={() => (doc = d.id)}>{d.label}</button>
        {/each}
      </div>
    </div>
  </div>

  {#if store.loading}
    <p class="muted" role="status">Loading the application</p>
  {:else if store.loadError || !detail}
    <div class="banner warn" role="alert">
      <span>This application could not be opened. {store.loadError} Nothing was changed.</span>
      <span class="banner-actions"><button class="linkbtn" onclick={() => store.load()}>Try again</button><a class="linkbtn" href="#library">Back to the library</a></span>
    </div>
  {:else}
    <div id="doc-panel-cv" role="tabpanel" aria-labelledby="doc-tab-cv" hidden={doc !== 'cv'}>
      <Bench {store} {zone} workspaceWidth={width} />
    </div>

    <div id="doc-panel-letter" role="tabpanel" aria-labelledby="doc-tab-letter" hidden={doc !== 'letter'}>
      {#if doc === 'letter'}
        <div class="single">
          <aside class="rules">
            <h2>Letter</h2>
            <ul class="checks">
              <li><svg width="16" height="16" aria-hidden="true"><rect x="2" y="2" width="12" height="12" fill="none" stroke="var(--ctl)" stroke-width="1.5"/></svg>
                <div><div class="t"><span class="num">{detail.letter_words ?? 'Not counted'}</span> body words</div><div class="d">{letter?.paragraphs?.length ?? 0} paragraphs, counted by the server from the saved letter.</div></div></li>
            </ul>
            <p class="muted small">Select a paragraph to edit it. The letter's word target covers all four paragraphs together.</p>
          </aside>
          <div class="out" bind:clientWidth={letterWidth}>
            <div class="readout"><span class="big">Cover letter</span><span class="note">{letter?.paragraphs?.length ?? 0} paragraphs, {detail.letter_words ?? 'uncounted'} words</span></div>
            <RenderBar {store} />
            <Versions {store} />
            {#if letter}
              <div class="pages"><LetterSheet content={detail.content} snapshot={detail.snapshot} k={pageScale(letterWidth, 1)} edit={store.edit} /></div>
            {:else}
              <p class="muted">No cover letter is saved with this application.</p>
            {/if}
          </div>
        </div>
      {/if}
    </div>

    <div id="doc-panel-answers" role="tabpanel" aria-labelledby="doc-tab-answers" hidden={doc !== 'answers'}>
      {#if doc === 'answers'}
        <div class="readonly-doc">
          {#if store.answers && store.answers.questions.length}
            <p class="muted lede">Answers saved with this application. Copy each into the portal. Editing and drafting arrive with WP9.</p>
            {#each store.answers.questions as q (q.id)}
              <div class="qa">
                <div class="q">{q.text}</div>
                {#if q.manual_only}<div class="manual"><b>Enter manually.</b> CV Tailor does not draft salary, availability or authorization answers.</div>{/if}
                <p class="answer">{q.answer || 'No answer saved yet.'}</p>
              </div>
            {/each}
          {:else}
            <p class="muted">No portal questions are saved for this application. Adding questions and drafting answers arrive with WP9.</p>
          {/if}
        </div>
      {/if}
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
