<script lang="ts">
  import { counterState } from '../../lib/counter';
  import { targetItems, targetLabel } from '../../lib/cvsheet';
  import { BUSY, isSaved, type CardEvent } from '../../lib/suggestions';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';
  import ClaimAiDraft from './ClaimAiDraft.svelte';
  import Counter from './Counter.svelte';

  let { store, number, pageLimit }: { store: WorkspaceStore; number: number; pageLimit: number | null } = $props();

  const card = $derived(store.card(number));
  const claim = $derived(store.claim(number));
  const s = $derived(`S${number}`);
  const busy = $derived(BUSY.has(card.phase));
  const has = $derived(targetItems(store.detail?.snapshot, claim.attach_to));
  const where = $derived(targetLabel(claim.target_label ?? ''));
  const isSkill = $derived(claim.attach_to.type === 'skill');
  const unit = $derived(isSkill ? 'item' : 'bullet');
  const send = (event: CardEvent) => store.dispatch(number, event);
  const revisionShort = $derived(card.revision ? card.revision.slice(-10) : '');

  const statusText = $derived(
    card.phase === 'dismissed' ? 'Dismissed'
      : card.phase === 'incv' ? 'In CV revision'
      : isSaved(card.phase) ? 'In profile'
      : card.phase === 'confirming' || card.phase === 'accepting' || card.phase === 'planning' ? 'Confirming'
      : 'Not reviewed',
  );
  const ids = $derived({
    err: `sg-err-${number}`,
    draft: `sg-draft-${number}`,
    draftCount: `sg-draft-count-${number}`,
    draftHint: `sg-draft-hint-${number}`,
    cv: `sg-cv-${number}`,
    cvCount: `sg-cv-count-${number}`,
    cvHint: `sg-cv-hint-${number}`,
    lead: `sg-lead-${number}`,
    desc: `sg-desc-${number}`,
    step: `sg-step-${number}`,
  });
  const draftInvalid = $derived(card.errorField === 'draft' || counterState(card.draft, claim.profile_entry_limit).over > 0);
  const cvInvalid = $derived(card.errorField === 'cv' || counterState(card.cvDraft, claim.cv_text_limit).over > 0);
</script>

<!-- Cards are focus stops so J/K and the single-key actions have a target (as in the ARIA feed pattern). -->
{#if card.phase === 'dismissed'}
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <article class="claim" tabindex="0" data-number={number} data-phase="dismissed"
    aria-label={`Suggested addition ${s}, ${claim.requirement ?? ''}, dismissed. Press U to restore.`}>
    <div class="dismissed-line">
      <span class="balloon small" aria-hidden="true" data-balloon={number}>{s}</span>
      <span class="what">{s} dismissed</span>
      <span>· <button class="linkbtn" data-act="restore" onclick={() => send({ type: 'restore' })}>Restore</button></span>
      <span class="why">{claim.requirement}. Your profile was not changed.</span>
    </div>
    {#if card.error}<p class="err" id={ids.err}>{card.error}</p>{/if}
  </article>
{:else}
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <article class="claim" tabindex="0" data-number={number} data-phase={card.phase} aria-busy={busy}
    aria-label={`Suggested addition ${s}: ${claim.requirement ?? ''}. ${statusText}.`}>
    <header>
      <span class="balloon" aria-hidden="true" data-balloon={number}>{s}</span>
      <div class="req"><span class="from">Posting asks for</span><span class="what">{claim.requirement}</span></div>
      <span class="state" class:ok={isSaved(card.phase)}>
        {#if isSaved(card.phase)}
          <svg width="12" height="12" aria-hidden="true"><circle cx="6" cy="6" r="5" fill="currentColor"/></svg>
        {:else}
          <svg width="12" height="12" aria-hidden="true"><circle cx="6" cy="6" r="4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>
        {/if}{statusText}{#if card.phase === 'incv'}&nbsp;<span class="num">{revisionShort}</span>{/if}
      </span>
    </header>

    {#if card.phase === 'editing'}
      <div class="editor">
        <label for={ids.draft}>Wording for your profile</label>
        <textarea id={ids.draft} value={card.draft} rows="4"
          aria-invalid={draftInvalid}
          aria-describedby={`${ids.draftHint} ${ids.draftCount}${card.errorField === 'draft' ? ` ${ids.err}` : ''}`}
          oninput={(e) => send({ type: 'draft', text: e.currentTarget.value })}></textarea>
        <div class="hint"><span id={ids.draftHint}>Must be true as written. A statement, not a question.</span><Counter text={card.draft} limit={claim.profile_entry_limit} id={ids.draftCount} /></div>
        {#if card.error && card.errorField === 'draft'}<p class="err" id={ids.err}>{card.error}</p>{/if}
      </div>
      {#if !isSkill}<ClaimAiDraft {store} {number} />{/if}
      <div class="acts">
        <button class="btn primary" data-act="save-edit" onclick={() => send({ type: 'save-edit' })}>Save wording</button>
        <button class="btn quiet" data-act="cancel" onclick={() => send({ type: 'cancel' })}>Cancel</button>
      </div>
    {:else}
      <p class="proposed">
        <span class="tag">{isSaved(card.phase) ? 'Confirmed by you' : 'Suggested wording, not yet confirmed'}</span>{card.wording}
      </p>
      <dl class="facts">
        <dt>Goes to</dt><dd>{where}</dd>
        <dt>Why</dt><dd>{claim.rationale}</dd>
        <dt>Profile has</dt><dd>{#if has.length}<ul class="has">{#each has as item, i (i)}<li>{item}</li>{/each}</ul>{:else}No matching fact.{/if}</dd>
      </dl>

      {#if card.phase === 'pending' || card.phase === 'planning'}
        {#if card.error}<p class="err" id={ids.err}>{card.error}</p>{/if}
        <div class="acts">
          <button class="btn primary" data-act="confirm" disabled={busy} onclick={() => send({ type: 'confirm' })}>
            {card.phase === 'planning' ? 'Preparing the change' : 'Mark true and add to profile'}
          </button>
          <button class="btn" data-act="edit" disabled={busy} onclick={() => send({ type: 'edit' })}>Edit wording</button>
          <button class="btn quiet" data-act="dismiss" disabled={busy} onclick={() => send({ type: 'dismiss' })}>Dismiss</button>
        </div>
      {:else if card.phase === 'confirming' || card.phase === 'accepting'}
        <div class="confirm" role="group" tabindex="-1" data-group aria-labelledby={ids.lead} aria-describedby={ids.desc}>
          <p id={ids.desc}><b id={ids.lead}>This changes your profile</b> ({store.profileId}). A backup is written first. Existing documents do not change.</p>
          <pre class="diff">{where}{#each has as line}{'\n'}  - {line}{/each}{#each card.plan?.changes.length ? [card.wording] : [] as line}{'\n'}<span class="add">+ - {line}</span>{/each}</pre>
          {#each card.plan?.warnings ?? [] as warning}<p class="warnline">Warning: {warning}</p>{/each}
          {#if card.plan && card.plan.changes.length === 0}
            <p class="err">Nothing to add: {card.plan.skipped.join('; ') || 'the profile would not change'}.</p>
          {/if}
          {#if card.error}<p class="err" id={ids.err}>{card.error}</p>{/if}
          <div class="acts">
            {#if card.plan && card.plan.changes.length}
              <button class="btn primary" data-act="accept" disabled={busy} onclick={() => send({ type: 'accept' })}>
                {card.phase === 'accepting' ? 'Adding to profile' : 'Yes, this is true: add to profile'}
              </button>
            {/if}
            <button class="btn quiet" data-act="cancel" disabled={busy} onclick={() => send({ type: 'cancel' })}>Cancel</button>
          </div>
        </div>
      {:else if card.phase === 'inprofile' || card.phase === 'cv-loading'}
        <div class="done-line"><span class="what">{s} saved to profile</span><span>· <button class="linkbtn" data-act="undo" disabled={busy} onclick={() => send({ type: 'undo' })}>Undo</button></span></div>
        {#if card.backup}<p class="muted small">A backup was written first: <span class="num">{card.backup}</span></p>{/if}
        {#if card.error}<p class="err" id={ids.err}>{card.error}</p>{/if}
        <div class="step">
          <span class="label">Step 2, optional: use it in this CV</span>
          <p>Your current CV stays as it is until you approve a revision. The original draft is always kept.</p>
          <div class="acts"><button class="btn" data-act="use" disabled={busy} onclick={() => send({ type: 'use' })}>{card.phase === 'cv-loading' ? 'Loading CV options' : 'Use in this CV'}</button></div>
        </div>
      {:else if card.phase === 'undo-confirm' || card.phase === 'undoing'}
        <div class="confirm" role="group" tabindex="-1" data-group aria-labelledby={ids.lead} aria-describedby={ids.desc}>
          <p id={ids.desc}><b id={ids.lead}>Undo adds back the profile from before {s}.</b> It restores <span class="num">{card.backup ?? 'the backup'}</span>. Any profile edits made after that backup are lost, including suggestions added after this one. Your current profile is saved as a new backup first. Documents and CV revisions do not change.</p>
          {#if card.error}<p class="err" id={ids.err}>{card.error}</p>{/if}
          <div class="acts">
            <button class="btn primary" data-act="undo-go" disabled={busy} onclick={() => send({ type: 'undo-go' })}>{card.phase === 'undoing' ? 'Restoring backup' : card.forceUndo ? 'Restore anyway' : 'Restore backup'}</button>
            <button class="btn quiet" data-act="cancel" disabled={busy} onclick={() => send({ type: 'cancel' })}>Cancel</button>
          </div>
        </div>
      {:else if card.phase === 'cvedit' || card.phase === 'cv-saving'}
        <div class="step" role="group" tabindex="-1" data-group aria-labelledby={ids.step}>
          <span class="label" id={ids.step}>Use {s} in this CV</span>
          {#if card.cvOptions?.entries.length}
            <fieldset class="radio-row" class:invalid={card.errorField === 'placement'} aria-describedby={card.errorField === 'placement' ? ids.err : undefined}>
              <legend class="vh">Where it goes</legend>
              <label><input type="radio" name={`pl-${number}`} checked={card.placement === 'add'} disabled={busy} onchange={() => send({ type: 'placement', value: 'add' })}> Add as a new {unit}</label>
              <label><input type="radio" name={`pl-${number}`} checked={card.placement === 'replace'} disabled={busy} onchange={() => send({ type: 'placement', value: 'replace' })}> Replace a {unit}</label>
            </fieldset>
            {#if card.placement === 'replace'}
              <div class="f">
                <label for={`sg-rep-${number}`}>The {unit} to replace</label>
                <select id={`sg-rep-${number}`} value={card.replaceAt === null ? '' : String(card.replaceAt)} disabled={busy}
                  onchange={(e) => send({ type: 'replace-at', index: e.currentTarget.value === '' ? null : Number(e.currentTarget.value) })}>
                  <option value="">Choose one</option>
                  {#each card.cvOptions.entries as entry, i}<option value={String(i)}>{entry}</option>{/each}
                </select>
              </div>
            {/if}
          {:else}
            <p>Adds it to the end of {where} in the CV.</p>
          {/if}
          <div class="editor">
            <label for={ids.cv}>CV wording</label>
            <textarea id={ids.cv} value={card.cvDraft} rows="3" disabled={busy}
              aria-invalid={cvInvalid}
              aria-describedby={`${ids.cvHint} ${ids.cvCount}${cvInvalid ? ` ${ids.err}` : ''}`}
              oninput={(e) => send({ type: 'cv-draft', text: e.currentTarget.value })}></textarea>
            <div class="hint"><span id={ids.cvHint}>{pageLimit ? `Checked against the ${pageLimit}-page limit when saved.` : 'Checked against the page limit when saved.'}</span><Counter text={card.cvDraft} limit={claim.cv_text_limit} id={ids.cvCount} /></div>
          </div>
          {#if card.error}<p class="err" id={ids.err}>{card.error}</p>{/if}
          <div class="acts">
            <button class="btn primary" data-act="approve" disabled={busy} onclick={() => send({ type: 'approve' })}>{card.phase === 'cv-saving' ? 'Rendering the revision' : 'Approve wording and save CV revision'}</button>
            <button class="btn quiet" data-act="cancel" disabled={busy} onclick={() => send({ type: 'cancel' })}>Cancel</button>
          </div>
        </div>
      {:else if card.phase === 'incv'}
        <div class="done-line">
          <span>Saved as CV revision <span class="num">{revisionShort}</span>. The original draft is kept.</span>
          {#if card.revision}<a class="linkbtn" href={store.revisionUrl(card.revision)} target="_blank" rel="noopener">Open the revision PDF</a>{/if}
        </div>
      {/if}
    {/if}
  </article>
{/if}
