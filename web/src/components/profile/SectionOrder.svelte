<script lang="ts">
  import type { ProfileEditor } from '../../lib/profile.svelte';
  import { humanize, type Json } from '../../lib/profileedit';

  /** CV section order and visibility. The names and defaults come from the server (`/sections`). */
  let { editor }: { editor: ProfileEditor } = $props();

  const meta = $derived(editor.sections);
  const preferred = $derived((editor.draft.cv_section_order as string[] | undefined) ?? []);
  const hidden = $derived((editor.draft.cv_hidden_sections as string[] | undefined) ?? []);
  // Sections in the order the CV uses them: the profile's own order first, then the rest as they default.
  const order = $derived(meta ? [...new Set([...preferred, ...meta.default_order])] : []);
  const extras = $derived(meta ? meta.hideable.filter((s) => !meta.default_order.includes(s)) : []);
  const label = (section: string) => (section === 'employer_projects' ? 'Projects under each employer' : humanize(section));

  function setOrder(next: string[]): void { editor.set(['cv_section_order'], next as Json); }
  function move(i: number, by: number): void {
    const next = [...order];
    const [item] = next.splice(i, 1);
    next.splice(i + by, 0, item);
    setOrder(next);
    // Keep the moved row's button focused after the list re-renders.
    queueMicrotask(() => document.querySelector<HTMLElement>(`[data-sec="${item}"] [data-dir="${by < 0 ? 'up' : 'down'}"]:not(:disabled)`)?.focus());
  }
  function show(section: string, visible: boolean): void {
    const next = visible ? hidden.filter((s) => s !== section) : [...hidden, section];
    editor.set(['cv_hidden_sections'], next as Json);
  }
</script>

{#if meta}
  <section class="pf-card" aria-labelledby="order-h">
    <h2 id="order-h">CV section order and visibility</h2>
    <p class="muted small">The CV lists sections in this order. A hidden section stays in your profile but is left out of the CV.</p>
    <ol class="pf-order">
      {#each order as section, i (section)}
        <li data-sec={section}>
          <span class="pf-oname">{label(section)}</span>
          <label class="pf-show"><input type="checkbox" checked={!hidden.includes(section)} onchange={(e) => show(section, e.currentTarget.checked)} /> Show<span class="vh"> {label(section)} on the CV</span></label>
          <span class="pf-tools">
            <button type="button" class="btn quiet" data-dir="up" aria-label="Move {label(section)} up" disabled={i === 0} onclick={() => move(i, -1)}>Up</button>
            <button type="button" class="btn quiet" data-dir="down" aria-label="Move {label(section)} down" disabled={i === order.length - 1} onclick={() => move(i, 1)}>Down</button>
          </span>
        </li>
      {/each}
    </ol>
    {#if extras.length}
      <ul class="pf-extras">
        {#each extras as section (section)}
          <li><label class="pf-show"><input type="checkbox" checked={!hidden.includes(section)} onchange={(e) => show(section, e.currentTarget.checked)} /> Show {label(section).toLowerCase()}</label></li>
        {/each}
      </ul>
    {/if}
  </section>
{/if}
