<script lang="ts">
  import type { SidecarsResponse, SidecarStatus } from '../../api/generated';

  /** Read-only: whether each optional file is there and valid. The app never shows or edits their text. */
  let { sidecars }: { sidecars: SidecarsResponse | null } = $props();

  const rows = $derived(sidecars ? [sidecars.writing_voice, sidecars.candidate_guidance] : []);
  const headline = (s: SidecarStatus) => (!s.present ? 'Absent' : s.valid ? 'Present, valid' : 'Present, invalid');
</script>

<section class="pf-card" aria-labelledby="side-h">
  <h2 id="side-h">Writing voice and candidate guidance</h2>
  <p class="muted small">Optional files beside your profile. This screen only reports on them; edit them in your private store.</p>
  <ul class="pf-status">
    {#each rows as s (s.filename)}
      <li data-state={s.state}>
        <b>{s.name ? s.name[0].toUpperCase() + s.name.slice(1) : s.filename}</b>
        <span class="pf-badge" class:bad={s.present && !s.valid}>{headline(s)}</span>
        <span class="pf-sum">{typeof s.summary === 'string' ? s.summary : ''}</span>
        {#if s.problem}<span class="err">{s.problem}</span>{/if}
        <span class="muted small num">{s.filename}</span>
      </li>
    {/each}
  </ul>
</section>
