<script lang="ts">
  import { tick } from 'svelte';
  import type { ProfileEditor } from '../../lib/profile.svelte';
  import { humanize } from '../../lib/profileedit';

  /** The plan, shown as a diff, before anything is written. Saving is a separate, explicit step. */
  let { editor }: { editor: ProfileEditor } = $props();

  let heading: HTMLElement | undefined = $state();
  const plan = $derived(editor.plan);
  const lines = $derived(
    (plan?.diff ?? '').split('\n').filter((l) => !l.startsWith('+++') && !l.startsWith('---') && l !== '').map((text) => ({
      kind: text.startsWith('@@') ? 'hunk' : text.startsWith('+') ? 'add' : text.startsWith('-') ? 'del' : 'ctx',
      text,
    })),
  );
  const word = { add: 'Added: ', del: 'Removed: ', hunk: '', ctx: '' };
  const kindLabel = (kind: string) => ({ set: 'Changed', insert: 'Added', remove: 'Removed', move: 'Moved' }[kind] ?? humanize(kind));

  $effect(() => {
    if (editor.phase === 'reviewing') void tick().then(() => heading?.focus());
  });
</script>

{#if plan && (editor.phase === 'reviewing' || editor.phase === 'saving')}
  <section class="pf-card pf-review" aria-labelledby="review-h">
    <h2 id="review-h" tabindex="-1" bind:this={heading}>Review before saving</h2>
    {#if !plan.changed}
      <p>Nothing would change in your profile.</p>
    {:else}
      <p><b>Saving copies your current profile.yaml to a dated backup first</b>, then writes the change below. The backup's name is shown once it is saved.</p>
      <ul class="pf-changes" aria-label="What will change">
        {#each plan.changes as change (change.path + change.kind)}
          <li><span class="pf-kind">{kindLabel(change.kind)}</span> <span class="num">{change.path}</span></li>
        {/each}
      </ul>
      <!-- svelte-ignore a11y_no_noninteractive_tabindex (a scrollable region must be reachable by keyboard) -->
      <pre class="pf-diff" tabindex="0" aria-label="Difference in profile.yaml">{#each lines as line, i (i)}<span class="d-{line.kind}"><span class="vh">{word[line.kind as keyof typeof word]}</span>{line.text}{'\n'}</span>{/each}</pre>
      {#each plan.warnings as warning (warning)}<p class="warnline" role="note">{warning}</p>{/each}
    {/if}
    <div class="pf-actions">
      <button type="button" class="btn primary" disabled={!plan.changed || editor.phase === 'saving'} onclick={() => editor.save()}>
        {editor.phase === 'saving' ? 'Saving…' : 'Save to profile'}
      </button>
      <button type="button" class="btn" disabled={editor.phase === 'saving'} onclick={() => editor.backToEditing()}>Keep editing</button>
    </div>
  </section>
{/if}
