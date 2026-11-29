<script lang="ts">
  import { paletteKeyLabel } from '../lib/platform';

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
      <dt><kbd>?</kbd></dt><dd>This sheet</dd>
      <dt><kbd>Esc</kbd></dt><dd>Close a dialog, or back out of an edit or confirm step</dd>
    </dl>
    <p class="muted note">Single-letter keys do nothing while you are typing in a field. Review shortcuts (J, K, A, E, D, U) arrive with the workspace screen.</p>
    <p><button class="btn" onclick={() => (open = false)}>Close</button></p>
  </div>
</dialog>
