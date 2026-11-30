<script lang="ts">
  import type { ProfileEditor } from '../../lib/profile.svelte';
  import { blankLike, entryTitle, fieldId, findSample, getAt, humanize, type Json, type PathPart, pathLabel, TEXT_LIST_KEYS } from '../../lib/profileedit';
  import FieldNode from './FieldNode.svelte';

  /**
   * One value of the profile, edited in place. It draws only what the profile already holds
   * (the keys the server sent), so it never adds a field of its own. Lists can be reordered,
   * shortened and extended; new entries copy the shape of an existing one.
   */
  let { editor, path, label, skip = [], level = 0, empty = null }: {
    editor: ProfileEditor; path: PathPart[]; label: string; skip?: string[]; level?: number;
    /** What clearing a text field stores: null (no value) for most fields, '' where an empty text is meaningful. */
    empty?: '' | null;
  } = $props();

  const value = $derived(getAt(editor.draft, path) as Json | undefined);
  const key = $derived(String(path[path.length - 1]));
  const id = $derived(fieldId(path));
  const errors = $derived(editor.problemsAt(path));
  const isList = $derived(Array.isArray(value));
  const isGroup = $derived(typeof value === 'object' && value !== null && !Array.isArray(value));
  const keys = $derived(isGroup ? Object.keys(value as object).filter((k) => !skip.includes(k)) : []);
  const items = $derived(isList ? (value as Json[]) : []);
  // Decided from the saved value, so a field does not change shape (and lose focus) while you type.
  const savedText = $derived(getAt(editor.original, path));
  const longText = $derived(['authorization_basis', 'tailoring_guidance'].includes(key) || (typeof savedText === 'string' && savedText.length > 60));
  const textItems = $derived(isList && (items.length > 0 ? items.every((i) => typeof i === 'string') : TEXT_LIST_KEYS.includes(key)));
  const sample = $derived(isList && !textItems ? findSample(editor.original, path) : undefined);
  const canAdd = $derived(textItems || (isList && blankLike(sample) !== null));

  function addItem(): void {
    editor.insert(path, items.length, textItems ? '' : (blankLike(sample) as Json));
  }

  function setText(event: Event): void {
    const text = (event.currentTarget as HTMLInputElement | HTMLTextAreaElement).value;
    editor.set(path, text === '' ? empty : text);
  }
  function setNumber(event: Event): void {
    const text = (event.currentTarget as HTMLInputElement).value;
    editor.set(path, text === '' ? null : Number(text));
  }
</script>

{#snippet message()}
  {#each errors as problem (problem.message)}
    <!-- A cleared required text reaches the server as "no value"; say what that means. -->
    <p class="err pf-err" id="{id}-err">{value === null && /valid string/i.test(problem.message) ? 'This field cannot be empty. Enter a value.' : problem.message}</p>
  {/each}
{/snippet}

{#if isList}
  <fieldset class="pf-list" class:nested={level > 0} aria-describedby={errors.length ? `${id}-err` : undefined}>
    <legend>{label} <span class="muted num">{items.length}</span></legend>
    {@render message()}
    {#if items.length === 0}
      <p class="muted small">{canAdd ? 'Nothing here yet.' : 'Nothing here yet. Add the first entry in profile.yaml; the app copies the shape of an existing entry.'}</p>
    {/if}
    <ol class="pf-items">
      {#each items as item, i (i)}
        {@const itemPath = [...path, i]}
        {@const title = entryTitle(item, i)}
        <li class="pf-item">
          {#if textItems}
            {@const itemId = fieldId(itemPath)}
            {@const itemErrors = editor.problemsAt(itemPath)}
            <div class="pf-row">
              <label class="vh" for={itemId}>{label}, item {i + 1}</label>
              <textarea id={itemId} rows="2" value={item as string} aria-invalid={itemErrors.length ? 'true' : undefined}
                aria-describedby={itemErrors.length ? `${itemId}-err` : undefined}
                oninput={(e) => editor.set(itemPath, e.currentTarget.value)}></textarea>
              <div class="pf-tools">
                <button type="button" class="btn quiet" aria-label="Move item {i + 1} up" disabled={i === 0} onclick={() => editor.move(path, i, i - 1)}>Up</button>
                <button type="button" class="btn quiet" aria-label="Move item {i + 1} down" disabled={i === items.length - 1} onclick={() => editor.move(path, i, i + 1)}>Down</button>
                <button type="button" class="btn quiet" aria-label="Remove item {i + 1}: {title}" onclick={() => editor.remove(itemPath)}>Remove</button>
              </div>
            </div>
            {#each itemErrors as problem (problem.message)}<p class="err pf-err" id="{itemId}-err">{problem.message}</p>{/each}
          {:else}
            <details class="pf-entry" open={editor.problems.some((p) => p.path.startsWith(pathLabel(itemPath))) || undefined}>
              <summary><span class="pf-etitle">{title}</span></summary>
              <div class="pf-body">
                <FieldNode {editor} path={itemPath} label={title} {skip} level={level + 1} />
                <div class="pf-tools">
                  <button type="button" class="btn quiet" aria-label="Move {title} up" disabled={i === 0} onclick={() => editor.move(path, i, i - 1)}>Move up</button>
                  <button type="button" class="btn quiet" aria-label="Move {title} down" disabled={i === items.length - 1} onclick={() => editor.move(path, i, i + 1)}>Move down</button>
                  <button type="button" class="btn quiet" aria-label="Remove {title}" onclick={() => editor.remove(itemPath)}>Remove entry</button>
                </div>
              </div>
            </details>
          {/if}
        </li>
      {/each}
    </ol>
    {#if canAdd}
      <p><button type="button" class="btn" onclick={addItem}>Add {textItems ? 'item' : 'entry'}<span class="vh"> to {label}</span></button></p>
    {/if}
  </fieldset>
{:else if isGroup}
  {#if level === 0 || keys.length}
    <div class="pf-group" class:nested={level > 0}>
      {#each keys as k (k)}
        <FieldNode {editor} path={[...path, k]} label={humanize(k)} level={level + 1} {empty} />
      {/each}
    </div>
  {/if}
{:else if typeof value === 'boolean'}
  <div class="pf-field pf-check">
    <input type="checkbox" {id} checked={value} onchange={(e) => editor.set(path, e.currentTarget.checked)} />
    <label for={id}>{label}</label>
  </div>
{:else if typeof value === 'number'}
  <div class="pf-field">
    <label for={id}>{label}</label>
    <input {id} type="number" value={value} aria-invalid={errors.length ? 'true' : undefined} aria-describedby={errors.length ? `${id}-err` : undefined} oninput={setNumber} />
    {@render message()}
  </div>
{:else}
  <div class="pf-field">
    <label for={id}>{label}</label>
    {#if longText}
      <textarea {id} rows="3" value={typeof value === 'string' ? value : ''} aria-invalid={errors.length ? 'true' : undefined} aria-describedby={errors.length ? `${id}-err` : undefined} oninput={setText}></textarea>
    {:else}
      <input {id} type="text" value={typeof value === 'string' ? value : ''} aria-invalid={errors.length ? 'true' : undefined} aria-describedby={errors.length ? `${id}-err` : undefined} oninput={setText} />
    {/if}
    {@render message()}
  </div>
{/if}
