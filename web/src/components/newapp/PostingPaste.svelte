<script lang="ts">
  import type { NewAppStore } from '../../lib/newapp.svelte';
  import { textOriginLabel } from '../../lib/newapp';

  let { store }: { store: NewAppStore } = $props();

  const reading = $derived(store.reading);
  const shown = $derived(store.text.trim() !== '' && reading !== null && !reading.valid);
  const status = $derived.by(() => {
    if (store.text.trim() === '') return 'Paste the full text, including requirements.';
    if (!reading) return 'Checking the posting.';
    const lines = `${reading.lines.toLocaleString('en-GB')} ${reading.lines === 1 ? 'line' : 'lines'}`;
    return `${lines}, ${reading.characters.toLocaleString('en-GB')} characters read. Paste the full text, including requirements.`;
  });
  const origin = $derived(store.text.trim() === '' ? '' : textOriginLabel(store.textOrigin, store.fullStatus === 'failed'));
</script>

<div class="na-block na-post">
  <div class="f">
    <label for="np-posting">Job posting</label>
    <textarea
      id="np-posting"
      value={store.text}
      oninput={(e) => store.editText(e.currentTarget.value)}
      aria-describedby="np-posting-help np-posting-problem"
      aria-invalid={shown}
      spellcheck="false"
      placeholder="Paste the posting text here"
    ></textarea>
    <span class="help" id="np-posting-help">{#if origin}{origin} {/if}{status}</span>
    <p class="na-problem" id="np-posting-problem" role="status" aria-live="polite">
      {#if shown && reading}<span class="na-mark" aria-hidden="true">!</span> {reading.message}{/if}
    </p>
  </div>
</div>
