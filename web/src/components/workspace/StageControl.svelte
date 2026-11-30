<script lang="ts">
  import type { LibraryApi } from '../../api/types';
  import Mark from '../library/Mark.svelte';
  import { STAGE_LABEL, stageMark, STAGES, type Stage } from '../../lib/stage';

  /**
   * Where this application stands: in progress, sent or not sending. The candidate's own note; it saves
   * at once, changes only a small file beside the application and never touches a document.
   */
  let { api, profileId, jobId, initial }: { api: LibraryApi; profileId: string; jobId: string; initial: Stage | undefined } = $props();

  // svelte-ignore state_referenced_locally
  let stage = $state<Stage>(initial ?? 'in_progress');
  let error = $state<string | null>(null);
  let saving = $state(false);
  const mark = $derived(stageMark(stage));

  async function change(next: Stage): Promise<void> {
    const before = stage;
    stage = next;
    saving = true;
    error = null;
    try {
      stage = (await api.setApplicationStage(profileId, jobId, next)).stage;
    } catch (e) {
      stage = before;
      error = e instanceof Error ? e.message : 'The stage could not be saved.';
    } finally {
      saving = false;
    }
  }
</script>

<label class="stage field-inline" for="ws-stage">
  <Mark shape={mark.shape} tone={mark.tone} />Stage
  <!-- Never `disabled` while saving: on Windows and Linux an arrow key changes a closed select at once,
       and disabling it then would throw keyboard focus out of the picker. A change mid-save is undone. -->
  <select id="ws-stage" value={stage} aria-disabled={saving}
          onchange={(e) => { if (saving) { e.currentTarget.value = stage; return; } void change(e.currentTarget.value as Stage); }}>
    {#each STAGES as s}<option value={s}>{STAGE_LABEL[s]}</option>{/each}
  </select>
</label>
{#if error}<span class="stage-err" role="alert">{error} The stage was not changed.</span>{/if}

<style>
  .stage { display: inline-flex; align-items: center; gap: 8px }
  select { height: 32px; border: 1px solid var(--ctl); border-radius: var(--radius); background: var(--panel); color: var(--ink); font: inherit; padding: 0 6px }
  .stage-err { color: var(--bad); font-size: var(--text-xs) }
</style>
