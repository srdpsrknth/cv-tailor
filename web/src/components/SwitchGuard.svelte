<script lang="ts">
  import type { CandidateStore } from '../lib/candidate.svelte';

  let { store }: { store: CandidateStore } = $props();
  let dialog: HTMLDialogElement;
  let cancelButton: HTMLButtonElement;
  const pending = $derived(store.pendingSwitch);
  const target = $derived(store.profiles.find((p) => p.id === pending?.to)?.name ?? 'no candidate');

  $effect(() => {
    if (pending && !dialog.open) {
      dialog.showModal();
      cancelButton.focus();
    } else if (!pending && dialog.open) {
      dialog.close();
    }
  });
</script>

<dialog aria-labelledby="guard-h" aria-describedby="guard-d" bind:this={dialog} oncancel={() => store.cancelPendingSwitch()}>
  <div class="sheetkeys">
    <h2 id="guard-h">Discard unsaved changes?</h2>
    <p id="guard-d">You have unsaved changes for {store.selected?.name ?? 'this candidate'}. Switching to {target} discards them.</p>
    <p class="guard-actions">
      <button class="btn primary" onclick={() => store.confirmPendingSwitch()}>Discard and switch</button>
      <button class="btn" bind:this={cancelButton} onclick={() => store.cancelPendingSwitch()}>Keep editing</button>
    </p>
  </div>
</dialog>
