<script lang="ts">
  import { measure, type Row } from '../../lib/answers';
  import type { AnswersStore } from '../../lib/answers.svelte';
  import { copyText } from '../../lib/clipboard';
  import Counter from '../workspace/Counter.svelte';

  let { store, row, number, onremove }: { store: AnswersStore; row: Row; number: number; onremove: () => void } = $props();

  let field = $state<HTMLTextAreaElement | null>(null);
  let copied = $state('');
  const m = $derived(measure(row));
  const hasLimit = $derived(!!row.max_characters || !!row.max_words);
  const describedBy = $derived(
    [row.max_characters ? `ans-cc-${row.id}` : '', row.max_words ? `ans-wc-${row.id}` : '', row.manual_only ? `ans-manual-${row.id}` : ''].filter(Boolean).join(' ') || undefined,
  );

  const limit = (value: string): number | null => {
    const n = Number.parseInt(value, 10);
    return Number.isFinite(n) && n > 0 ? n : null;
  };

  async function copy(): Promise<void> {
    const result = await copyText(row.answer, field);
    copied = result === 'copied' ? `Answer ${number} copied.` : 'Copy was blocked. The answer is selected: press Ctrl+C, or Command+C on a Mac.';
  }

  $effect(() => {
    // A message about one answer must not follow you to the next.
    void row.id;
    copied = '';
  });
</script>

<div class="ans-editor" id="ans-editor" role="tabpanel" aria-labelledby={`ans-tab-${row.id}`}>
  <div class="qhead">
    <label for="ans-q-text" class="qlabel">Question {number}</label>
    <button class="btn quiet" onclick={onremove}>Remove question</button>
  </div>
  <textarea id="ans-q-text" class="qtext" rows="2" value={row.text} oninput={(e) => store.update(row.id, { text: e.currentTarget.value })}></textarea>

  <details class="more">
    <summary>Limits, notes and confirmed facts</summary>
    <div class="grid2">
      <div>
        <label for="ans-maxc">Character limit</label>
        <input id="ans-maxc" type="number" min="1" inputmode="numeric" value={row.max_characters ?? ''}
          oninput={(e) => store.update(row.id, { max_characters: limit(e.currentTarget.value) })} />
      </div>
      <div>
        <label for="ans-maxw">Word limit</label>
        <input id="ans-maxw" type="number" min="1" inputmode="numeric" value={row.max_words ?? ''}
          oninput={(e) => store.update(row.id, { max_words: limit(e.currentTarget.value) })} />
      </div>
    </div>
    <label for="ans-notes">Notes for the draft</label>
    <textarea id="ans-notes" rows="2" value={row.notes} oninput={(e) => store.update(row.id, { notes: e.currentTarget.value })}></textarea>
    <label for="ans-facts">Confirmed facts, one per line</label>
    <textarea id="ans-facts" rows="3" value={row.factsText} aria-describedby="ans-facts-hint"
      oninput={(e) => store.update(row.id, { factsText: e.currentTarget.value })}></textarea>
    <p id="ans-facts-hint" class="muted small">Drafts use only facts you add here, your saved profile and the posting.</p>
    <label class="check">
      <input type="checkbox" checked={row.manual_only} onchange={(e) => store.setManual(row.id, e.currentTarget.checked)} />
      <span>Enter this one manually. Use it for salary, availability and work authorization. It is never drafted.</span>
    </label>
  </details>

  {#if row.manual_only}
    <div class="manual" id={`ans-manual-${row.id}`}><b>Enter manually.</b> CV Tailor does not draft salary, availability or work-authorization answers. Type your own.</div>
  {/if}

  {#if row.suggestion !== null}
    <div class="suggestion" role="group" aria-label={`New draft for question ${number}`}>
      <h3>New draft</h3>
      <p class="muted small">Your typed answer is unchanged. Using the draft replaces it.</p>
      <p class="suggest-text">{row.suggestion}</p>
      <div class="row">
        <button class="btn primary" onclick={() => store.useDraft(row.id)}>Use this draft</button>
        <button class="btn" onclick={() => store.keepTyped(row.id)}>Keep my text</button>
      </div>
    </div>
  {/if}

  <label for="ans-answer" class="qlabel">Answer to question {number}</label>
  <textarea id="ans-answer" class="answer" bind:this={field} rows="8" value={row.answer} aria-invalid={m.over} aria-describedby={describedBy}
    oninput={(e) => store.update(row.id, { answer: e.currentTarget.value })}></textarea>

  <div class="row ans-meter">
    <span class="counts">
      {#if row.max_characters}<Counter text={row.answer} limit={row.max_characters} id={`ans-cc-${row.id}`} />{/if}
      {#if row.max_words}<Counter text={row.answer} limit={row.max_words} unit="words" id={`ans-wc-${row.id}`} />{/if}
      {#if !hasLimit}<span class="num muted">{m.characters} characters, {m.words} words. No limit set.</span>{/if}
    </span>
    <span class="actions"><button class="btn" disabled={!row.answer} onclick={copy}>Copy answer</button></span>
  </div>
  <p class="muted small" role="status">{copied}</p>
</div>
