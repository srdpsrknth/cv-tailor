<script lang="ts">
  import { letterKey } from '../../lib/edits';
  import type { EditSession } from '../../lib/edits.svelte';
  import { SHEET } from '../../lib/zones';
  import EditableItem from './EditableItem.svelte';

  /** The saved cover letter on one sheet, scaled as a whole like the CV pages. Paragraphs edit in place (WP7). */
  let { content, snapshot, k, edit }: { content: unknown; snapshot: unknown; k: number; edit?: EditSession } = $props();

  type Json = Record<string, unknown>;
  const isObj = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v);
  const letter = $derived(isObj(content) && isObj(content.cover_letter) ? content.cover_letter : {});
  const identity = $derived(isObj(snapshot) && isObj(snapshot.identity) ? snapshot.identity : {});
  const paragraphs = $derived(Array.isArray(letter.paragraphs) ? (letter.paragraphs as unknown[]).map(String) : []);
  const padPx = (15 / 25.4) * 72 * (SHEET.width / 595.276);

  /** The whole letter's text with one paragraph replaced by the draft, for the word counter. */
  const letterWith = (index: number) => (draft: string) =>
    paragraphs.map((p, i) => (i === index ? draft : edit?.textOf(letterKey(i), p) ?? p)).join(' ');
</script>

<div class="leaf letter-leaf" style={`--k:${k}; --pad:${padPx}px`}>
  <div class="unit">
    <section class="sheet letter" aria-label="Cover letter, page 1 of 1">
      <div class="body">
        <div class="cv-name small">{String(identity.full_name ?? '')}</div>
        <div class="cv-contact">{[identity.location, identity.email].filter(Boolean).join('  |  ')}</div>
        <p class="to">{String(letter.company_name ?? '')}<br />{String(letter.role_title ?? '')}</p>
        {#each paragraphs as p, i (i)}
          {#if edit}
            <EditableItem session={edit} key={letterKey(i)} text={edit.textOf(letterKey(i), p)} original={p} kind="paragraph" tag="p" cls="letter-p" letterWith={letterWith(i)} />
          {:else}
            <p>{p}</p>
          {/if}
        {/each}
        <p>{String(letter.closing_line ?? '')}<br />{String(letter.signature_name ?? '')}</p>
      </div>
      <span class="folio">Letter 1 / 1</span>
    </section>
    <div></div>
  </div>
</div>
