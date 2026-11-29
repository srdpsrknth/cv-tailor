<script lang="ts">
  import type { NewAppStore } from '../../lib/newapp.svelte';

  let { store }: { store: NewAppStore } = $props();

  const layouts = $derived(store.options?.layouts ?? []);
  const chosenLayout = $derived(layouts.find((l) => l.id === store.layoutId));
  const catalogue = $derived(store.models?.models ?? []);
  const defaultModel = $derived(store.models?.default_model ?? null);
  const chosen = $derived(catalogue.find((m) => m.id === (store.model || defaultModel)));
</script>

<div class="na-block">
  <h2>Options</h2>
  {#if layouts.length > 0}
    <fieldset class="f na-fieldset">
      <legend class="lab">CV layout</legend>
      <div class="radio-row">
        {#each layouts as layout (layout.id)}
          <label>
            <input type="radio" name="np-layout" value={layout.id} checked={store.layoutId === layout.id} onchange={() => store.setLayout(layout.id)} />
            {layout.label}
          </label>
        {/each}
      </div>
      {#if chosenLayout}<span class="help">{chosenLayout.help}</span>{/if}
    </fieldset>
  {/if}
  <div class="f">
    {#if catalogue.length > 0}
      <label for="np-model">Model</label>
      <select id="np-model" value={store.model} onchange={(e) => store.setModel(e.currentTarget.value)} aria-describedby="np-model-help">
        <option value="">Use the configured model{defaultModel ? ` (${defaultModel})` : ''}</option>
        {#each catalogue as m (m.id)}
          <option value={m.id}>{m.label}</option>
        {/each}
      </select>
      <span class="help" id="np-model-help">
        {#if chosen}{chosen.guidance}{:else}Only the curated catalogue is offered.{/if}
      </span>
    {:else}
      <span class="lab">Model</span>
      <span>{defaultModel ?? 'The configured model'}</span>
      <span class="help">Your provider has no curated model list, so the configured model is used.</span>
    {/if}
  </div>
</div>
