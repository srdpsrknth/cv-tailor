<script lang="ts">
  import { tick } from 'svelte';
  import type { ClaimDraftOut } from '../../api/generated';
  import { runSpend } from '../../lib/runspend.svelte';
  import type { WorkspaceStore } from '../../lib/workspace.svelte';
  import Counter from './Counter.svelte';

  /**
   * "Send notes and draft with AI (paid)" for one suggested addition (ADR 0028; parity with the
   * Streamlit claims panel, WP12). The person writes what they actually did; the model drafts
   * wording from those notes and the role's existing facts. The draft only fills the wording box:
   * nothing is saved until "Save wording", and nothing reaches the profile until the usual approval.
   * The paid call sits behind a confirm group, and its cost is recorded for the month's spend.
   */
  let { store, number }: { store: WorkspaceStore; number: number } = $props();

  const claim = $derived(store.claim(number));
  let notes = $state('');
  let confirming = $state(false);
  let busy = $state(false);
  let problem = $state<string | null>(null);
  let result = $state<ClaimDraftOut | null>(null);
  let group = $state<HTMLElement | undefined>();
  const id = (part: string) => `sg-ai-${number}-${part}`;
  const money = (usd: number) => `$${usd.toFixed(4)}`;

  async function ask(): Promise<void> {
    if (!notes.trim()) {
      problem = 'Write what you did first. The draft is made from your notes and the facts already in your profile.';
      document.getElementById(id('notes'))?.focus();
      return;
    }
    problem = null;
    confirming = true;
    await tick();
    group?.focus();
    store.say('This draft is paid. Choose Send and draft, or Cancel.');
  }

  async function back(): Promise<void> {
    confirming = false;
    await tick();
    document.getElementById(id('open'))?.focus();
  }

  async function send(): Promise<void> {
    busy = true;
    problem = null;
    try {
      result = await store.api.draftClaim(store.profileId, store.jobId, number, notes, true);
      store.dispatch(number, { type: 'draft', text: result.profile_entry });
      confirming = false;
      store.say(`Draft ready in the wording box. ${result.cost_estimated ? 'Estimated' : 'Reported'} cost ${money(result.cost_usd)}. Nothing is saved until you choose Save wording.`);
      runSpend.refreshMonth();
      await tick();
      document.getElementById(`sg-draft-${number}`)?.focus();
    } catch (error) {
      problem = error instanceof Error ? error.message : 'The draft could not be made. Your notes are kept.';
      await tick();
      group?.focus();
    } finally {
      busy = false;
    }
  }
</script>

<details class="ai-draft" data-ai-draft={number}>
  <summary>Draft the wording with AI from your notes (paid)</summary>
  <div class="ai-body">
    <label for={id('notes')}>What you actually did (confirmed context)</label>
    <textarea id={id('notes')} rows="3" bind:value={notes} aria-describedby={`${id('help')} ${id('count')}`}
      aria-invalid={problem && !confirming ? 'true' : undefined}></textarea>
    <div class="hint"><span id={id('help')}>Sent with this role's existing facts and the posting's requirement. The draft fills the wording box; nothing is saved by it.</span>
      <Counter text={notes} limit={claim.profile_entry_limit} id={id('count')} /></div>
    {#if problem && !confirming}<p class="err" role="alert">{problem}</p>{/if}
    {#if !confirming}
      <p><button class="btn" id={id('open')} data-act="ai-draft" onclick={ask} disabled={busy}>Send notes and draft with AI (paid)</button></p>
    {:else}
      <!-- Esc closes this confirm step only, not the whole wording editor. -->
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <div class="confirm" role="group" tabindex="-1" bind:this={group} data-group aria-labelledby={id('lead')} aria-describedby={id('desc')}
        onkeydown={(e) => { if (e.key === 'Escape' && !busy) { e.preventDefault(); e.stopPropagation(); void back(); } }}>
        <p id={id('desc')}><b id={id('lead')}>This draft is paid.</b> It sends your notes, the facts your profile already has for
          {claim.target_label || 'this entry'} and the posting's requirement to the configured AI provider. One call; its cost is recorded.</p>
        {#if problem}<p class="err" role="alert">{problem}</p>{/if}
        <div class="acts">
          <button class="btn primary" data-act="ai-draft-go" onclick={send} disabled={busy}>{busy ? 'Drafting' : 'Send and draft'}</button>
          <button class="btn quiet" data-act="ai-draft-no" onclick={back} disabled={busy}>Cancel</button>
        </div>
      </div>
    {/if}
    {#if result}
      <p class="muted small" role="status">{result.cost_estimated ? 'Estimated cost' : 'Reported cost'}: <span class="num">{money(result.cost_usd)}</span>. Proposed CV bullet: {result.cv_bullet}</p>
    {/if}
  </div>
</details>
