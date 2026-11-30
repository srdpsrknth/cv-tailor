<script lang="ts">
  import type { Row } from '../../lib/answers';
  import type { AnswersStore } from '../../lib/answers.svelte';

  let { store, row }: { store: AnswersStore; row: Row | null } = $props();

  let url = $state('');
  let snippet = $state('');
  let adding = $state(false);

  const SOURCE: Record<string, string> = {
    saved_profile: 'Your saved profile',
    current_profile: 'Your current profile',
    posting: 'The posting',
    confirmed_fact: 'A fact you confirmed',
    company_public: 'A public source you added',
  };

  async function addSource(): Promise<void> {
    adding = true;
    const ok = await store.addSource(url, snippet);
    adding = false;
    if (ok) { url = ''; snippet = ''; }
  }

  function addFacts(): void {
    const details = document.querySelector<HTMLDetailsElement>('.ans-editor details.more');
    if (details) details.open = true;
    document.getElementById('ans-facts')?.focus();
  }
</script>

<aside class="ans-side" aria-label="Evidence and sources">
  <section aria-labelledby="ans-ev-h">
    <h2 id="ans-ev-h">What this answer is based on</h2>
    {#if !row}
      <p class="muted">Select a question.</p>
    {:else if row.manual_only}
      <p>CV Tailor does not draft salary, availability or work-authorization answers. Type your own figure.</p>
    {:else}
      {#if row.draft?.status === 'needs_facts'}
        <div class="notice" role="note">
          <b>Needs facts.</b> The draft could not say this without facts you have not confirmed:
          <ul>{#each row.draft.missing_facts as fact (fact)}<li>{fact}</li>{/each}</ul>
          <button class="btn" onclick={addFacts}>Add confirmed facts</button>
        </div>
      {:else if row.draft && row.draft.status !== 'drafted'}
        <div class="notice" role="note"><b>{row.draft.status === 'over_limit' ? 'Draft over your limit.' : 'No draft.'}</b> {row.draft.message || 'Try again, or write this answer yourself.'}</div>
      {/if}
      {#if row.evidence.length}
        {#each row.evidence as item (item.id)}
          <div class="ev">
            <div class="src-l">{SOURCE[item.source] ?? item.source}{item.used_in?.length ? ', also used in your CV or letter' : ''}</div>
            <blockquote>{item.text}</blockquote>
            {#if item.url}<div class="muted small ev-url">{item.url}</div>{/if}
          </div>
        {/each}
        <p class="muted small">A draft needs your review. Check each claim against what is shown here before you use it.</p>
      {:else if !row.draft}
        <p class="muted">Draft this answer to see what it is based on. Evidence is shown for drafts only, never for text you typed.</p>
      {/if}
    {/if}
  </section>

  <section aria-labelledby="ans-src-h">
    <h2 id="ans-src-h">Public company sources <span class="num muted">{store.sources.length} of {store.maxSources}</span></h2>
    <p class="muted small">Paste a public page's address and the passage that matters. Nothing is fetched.</p>
    {#if store.sources.length}
      <ul class="sources">
        {#each store.sources as source, i (source.url + i)}
          <li><div class="ev-url">{source.url}</div><div class="small">{source.snippet}</div>
            <button class="btn quiet" onclick={() => store.removeSource(i)}>Remove source</button></li>
        {/each}
      </ul>
    {/if}
    <label for="ans-src-url">Page address</label>
    <input id="ans-src-url" type="url" bind:value={url} disabled={store.atSourceLimit} />
    <label for="ans-src-snip">Passage</label>
    <textarea id="ans-src-snip" rows="3" bind:value={snippet} disabled={store.atSourceLimit}></textarea>
    <button class="btn" disabled={!url.trim() || !snippet.trim() || adding || store.atSourceLimit} onclick={addSource}>Add source</button>
    {#if store.atSourceLimit}<p class="muted small">This sheet holds up to {store.maxSources} public sources.</p>{/if}
  </section>
</aside>
