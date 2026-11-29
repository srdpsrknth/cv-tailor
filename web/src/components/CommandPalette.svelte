<script lang="ts">
  import { tick } from 'svelte';
  import { filterCommands, resultsAnnouncement, type Command } from '../lib/palette';

  let { open = $bindable(false), commands }: { open: boolean; commands: Command[] } = $props();

  let dialog: HTMLDialogElement;
  let input: HTMLInputElement;
  let query = $state('');
  let active = $state(0);
  let opener: Element | null = null;

  const results = $derived(filterCommands(commands, query));
  const announcement = $derived(resultsAnnouncement(results.length, query));
  const optionId = (index: number) => `pal-opt-${index}`;

  $effect(() => {
    if (open && !dialog.open) {
      opener = document.activeElement;
      query = '';
      active = 0;
      dialog.showModal();
      void tick().then(() => input.focus());
    } else if (!open && dialog.open) {
      dialog.close();
    }
  });

  $effect(() => {
    // Keep the active option valid when the result list shrinks.
    if (active >= results.length) active = Math.max(0, results.length - 1);
  });

  function run(command: Command): void {
    open = false;
    // Run after the dialog has closed and handed focus back, so a command that moves focus
    // (to a suggestion, a confirm group) keeps it.
    void tick().then(() => setTimeout(() => command.run(), 0));
  }

  function onKeydown(event: KeyboardEvent): void {
    if (event.key === 'ArrowDown') {
      active = results.length ? (active + 1) % results.length : 0;
      event.preventDefault();
    } else if (event.key === 'ArrowUp') {
      active = results.length ? (active - 1 + results.length) % results.length : 0;
      event.preventDefault();
    } else if (event.key === 'Home') {
      active = 0;
      event.preventDefault();
    } else if (event.key === 'End') {
      active = Math.max(0, results.length - 1);
      event.preventDefault();
    } else if (event.key === 'Enter' && results[active]) {
      event.preventDefault();
      run(results[active]);
    }
  }

  function onClose(): void {
    open = false;
    // Navigation commands move focus themselves; otherwise return it to where the user was.
    if (opener instanceof HTMLElement && document.activeElement === document.body) opener.focus();
  }
</script>

<dialog class="pal" aria-label="Command palette" bind:this={dialog} onclose={onClose}
  onclick={(event) => { if (event.target === dialog) open = false; }}>
  <label class="vh" for="pal-in">Search actions</label>
  <input
    id="pal-in"
    bind:this={input}
    bind:value={query}
    placeholder="Type an action"
    autocomplete="off"
    role="combobox"
    aria-expanded="true"
    aria-controls="pal-list"
    aria-autocomplete="list"
    aria-activedescendant={results.length ? optionId(active) : undefined}
    onkeydown={onKeydown}
  />
  <ul id="pal-list" role="listbox" aria-label="Actions" hidden={results.length === 0}>
    {#each results as command, index (command.id)}
      <!-- svelte-ignore a11y_click_events_have_key_events -- keyboard use goes through the combobox input (aria-activedescendant) -->
      <li id={optionId(index)} role="option" aria-selected={index === active} onclick={() => run(command)} onmousemove={() => (active = index)}>
        <span>{command.label}</span>{#if command.hint}<kbd>{command.hint}</kbd>{/if}
      </li>
    {/each}
  </ul>
  {#if results.length === 0}
    <p class="pal-empty">No action matches "{query}". Try a screen name such as Library.</p>
  {/if}
  <p class="vh" role="status" aria-live="polite">{announcement}</p>
</dialog>
