<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { counterProblem, counterState } from '../../lib/counter';
  import type { EditSession } from '../../lib/edits.svelte';
  import { letterKey } from '../../lib/edits';
  import '../../styles/edit.css';
  import Counter from './Counter.svelte';

  /**
   * One editable bullet or letter paragraph on the sheet (ACCEPTANCE.md, "Keyboard and focus"):
   * a button named "Edit bullet: …" that opens a text box in place. Enter keeps the edit, Esc
   * restores the earlier wording, and the shared counter shows the server's limit. An edited
   * item carries the "M" marker and a "Revert" link, so the saved wording is always one step away.
   */
  let {
    session,
    key,
    text,
    original,
    kind = 'bullet',
    tag = 'div',
    cls = 'cv-b',
    /** Extra text for a letter paragraph's counter: the whole letter with this draft in it. */
    letterWith,
    children,
  }: {
    session: EditSession;
    key: string;
    text: string;
    original: string;
    kind?: 'bullet' | 'paragraph';
    tag?: 'div' | 'p';
    cls?: string;
    letterWith?: (draft: string) => string;
    children?: import('svelte').Snippet;
  } = $props();

  const editing = $derived(session.active?.key === key);
  const edited = $derived(text !== original);
  const limit = $derived(kind === 'bullet' ? session.limits?.bullet_chars ?? null : null);
  const ids = $derived({ count: `ed-count-${key.replace(/[^\w]/g, '-')}`, err: `ed-err-${key.replace(/[^\w]/g, '-')}`, note: `ed-note-${key.replace(/[^\w]/g, '-')}` });
  const draft = $derived(session.active?.draft ?? '');
  const over = $derived(limit !== null && counterState(draft, limit).over > 0);
  const problem = $derived(editing ? session.state.problem ?? (over ? counterProblem(counterState(draft, limit!)) : null) : null);

  let button = $state<HTMLElement | undefined>();
  let field = $state<HTMLTextAreaElement | undefined>();

  function grow(): void {
    if (!field) return;
    field.style.height = 'auto';
    field.style.height = `${field.scrollHeight}px`;
  }

  function open(): void {
    session.begin(key, original);
  }

  function onButtonKey(event: KeyboardEvent): void {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      open();
    }
  }

  function onFieldKey(event: KeyboardEvent): void {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      session.cancel();
    } else if (event.key === 'Enter' && !event.isComposing) {
      // A bullet or paragraph is one block of text: Enter keeps it.
      event.preventDefault();
      session.commit(original);
    }
  }

  // Focus the box when the editor opens, and the button again when it closes.
  $effect(() => {
    if (editing && field) {
      field.focus();
      field.setSelectionRange(field.value.length, field.value.length);
      grow();
    }
  });
  $effect(() => {
    if (!editing && button && session.takeFocus(key)) void tick().then(() => button?.focus());
  });
  onMount(() => {
    // The item may have moved to another page while the sheet re-measured: take focus there.
    if (!editing && session.takeFocus(key)) void tick().then(() => button?.focus());
  });
</script>

<svelte:element this={tag} class={`${cls} editable`} class:editing class:edited data-edit-key={key}>
  {#if editing}
    <textarea bind:this={field} class="edit-box" rows="1" value={draft} spellcheck="true"
      aria-label={kind === 'bullet' ? 'Editing bullet' : 'Editing paragraph'}
      aria-invalid={problem !== null}
      aria-describedby={`${ids.count} ${ids.note}${problem ? ` ${ids.err}` : ''}`}
      oninput={(e) => { session.type(e.currentTarget.value); grow(); }}
      onkeydown={onFieldKey}
      onblur={() => session.commit(original, false)}></textarea>
    <span class="edit-meta">
      {#if limit !== null}
        <Counter text={draft} {limit} id={ids.count} />
      {:else if letterWith && session.limits}
        <Counter text={letterWith(draft)} limit={session.limits.letter_words_max} unit="words" id={ids.count} />
      {:else}
        <span class="num counter" id={ids.count}></span>
      {/if}
      <span class="edit-hint" id={ids.note}>Enter keeps it. Esc restores the earlier wording.</span>
      {#if edited}<button type="button" class="linkbtn" data-act="revert" onmousedown={(e) => e.preventDefault()} onclick={() => session.revert(key)}>Revert to saved</button>{/if}
    </span>
    {#if problem}<span class="edit-err" id={ids.err} role="alert">{problem}</span>{/if}
  {:else}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <span bind:this={button} role="button" tabindex="0" class="edit-target"
      aria-label={`Edit ${kind}: ${text}`} aria-describedby={edited ? ids.note : undefined}
      onclick={open} onkeydown={onButtonKey}>{#if children}{@render children()}{:else}{text}{/if}</span>
    {#if edited}
      <span class="mmark" aria-hidden="true" title="Manually edited">M</span>
      <span class="vh" id={ids.note}>Edited by you. Select to change it again.</span>
    {/if}
  {/if}
</svelte:element>
