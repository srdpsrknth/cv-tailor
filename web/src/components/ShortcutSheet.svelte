<script lang="ts">
  import { paletteKeyLabel } from '../lib/platform';
  import { shortcuts } from '../lib/shortcuts.svelte';

  let { open = $bindable(false) }: { open: boolean } = $props();

  let dialog: HTMLDialogElement;
  let opener: Element | null = null;

  $effect(() => {
    if (open && !dialog.open) {
      opener = document.activeElement;
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  });

  function onClose(): void {
    open = false;
    if (opener instanceof HTMLElement) opener.focus();
  }
</script>

<dialog aria-labelledby="keys-h" bind:this={dialog} onclose={onClose}
  onclick={(event) => { if (event.target === dialog) open = false; }}>
  <div class="sheetkeys">
    <h2 id="keys-h">Keyboard shortcuts</h2>
    <dl>
      <dt><kbd>{paletteKeyLabel()}</kbd></dt><dd>Command palette</dd>
      <dt><kbd>J</kbd> <kbd>K</kbd></dt><dd>Next or previous suggested addition, when the list has focus</dd>
      <dt><kbd>A</kbd></dt><dd>Mark the focused suggestion true and add it to the profile (asks first)</dd>
      <dt><kbd>E</kbd></dt><dd>Edit the focused suggestion's wording</dd>
      <dt><kbd>D</kbd></dt><dd>Dismiss the focused suggestion</dd>
      <dt><kbd>U</kbd></dt><dd>Restore a dismissed suggestion, or undo adding it to the profile (asks first)</dd>
      <dt><kbd>?</kbd></dt><dd>This sheet</dd>
      <dt><kbd>Esc</kbd></dt><dd>Close a dialog, or back out of an edit or confirm step</dd>
    </dl>
    {#if !shortcuts.singleKeys}<p class="note"><b>Single-key shortcuts are turned off</b> (Settings, Keyboard). The one-letter keys above do nothing; use the buttons.</p>{/if}
    <p class="muted note">Single-letter keys act only on the focused suggestion and do nothing while you are typing in a field.</p>
    <p><button class="btn" onclick={() => (open = false)}>Close</button></p>
  </div>
</dialog>
