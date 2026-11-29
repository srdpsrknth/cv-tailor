<script lang="ts">
  import type { ProfileEditor } from '../../lib/profile.svelte';
  import { countryRuleLines, fieldId, getAt, type Json } from '../../lib/profileedit';
  import FieldNode from './FieldNode.svelte';

  /**
   * Work-authorization rules: which label the CV shows, which countries are home, and one override per
   * country. The plain-words panel restates what is stored; it does not write authorization wording.
   * Employer sponsorship and permit support belong in the cover letter, never in the CV.
   */
  let { editor }: { editor: ProfileEditor } = $props();

  const rules = $derived(editor.draft.rules as Json | undefined);
  const hasRules = $derived(typeof rules === 'object' && rules !== null && !Array.isArray(rules));
  const overrides = $derived(hasRules ? Object.keys((getAt(rules as Json, ['country_overrides']) as object | null) ?? {}) : []);
  const lines = $derived(countryRuleLines(rules));
  let newCountry = $state('');
  let addError = $state('');

  function startRules(): void {
    editor.set(['rules'], { country_overrides: {}, home_countries: [], local_permit_countries: [], visa_label: null });
  }
  function addCountry(): void {
    const name = newCountry.trim();
    if (!name) { addError = 'Enter a country name first.'; return; }
    if (overrides.some((c) => c.toLowerCase() === name.toLowerCase())) { addError = `${name} already has an override.`; return; }
    addError = '';
    if (!hasRules) startRules();
    if (!getAt(editor.draft, ['rules', 'country_overrides'])) editor.set(['rules', 'country_overrides'], {});
    editor.set(['rules', 'country_overrides', name], { work_authorization: '', requires_employer_support: true, authorization_basis: null, tailoring_guidance: null });
    newCountry = '';
    queueMicrotask(() => document.getElementById(fieldId(['rules', 'country_overrides', name, 'work_authorization']))?.focus());
  }
</script>

<section class="pf-card" aria-labelledby="wa-h">
  <h2 id="wa-h">Work authorization</h2>
  <p class="muted small">Only wording you confirm here reaches your documents. The CV never carries sponsorship text; permit support is stated in the cover letter, where the rule below asks for it.</p>

  {#if !hasRules}
    <p>No work-authorization rules are set in this profile.</p>
  {:else}
    <div class="pf-group">
      <FieldNode {editor} path={['rules', 'visa_label']} label="Default label for other countries" />
      <FieldNode {editor} path={['rules', 'home_countries']} label="Home countries" />
      <FieldNode {editor} path={['rules', 'local_permit_countries']} label="Countries that issue their own permit" />
    </div>
  {/if}

  <h3 class="pf-h3">Country overrides</h3>
  {#if overrides.length === 0}<p class="muted small">No country has its own rule yet.</p>{/if}
  {#each overrides as country (country)}
    {@const base = ['rules', 'country_overrides', country]}
    <fieldset class="pf-override">
      <legend>{country}</legend>
      <FieldNode {editor} path={[...base, 'work_authorization']} label="Label shown on the CV (leave empty to show none)" empty="" />
      <FieldNode {editor} path={[...base, 'requires_employer_support']} label="The employer must support the permit (the cover letter says so)" />
      <FieldNode {editor} path={[...base, 'authorization_basis']} label="Basis for this status (your own note)" />
      <FieldNode {editor} path={[...base, 'tailoring_guidance']} label="Tailoring guidance for this country" />
      <p><button type="button" class="btn quiet" onclick={() => editor.remove(base)}>Remove the {country} override</button></p>
    </fieldset>
  {/each}
  <div class="pf-add">
    <div class="pf-field">
      <label for="new-country">Country for a new override</label>
      <input id="new-country" type="text" bind:value={newCountry} aria-invalid={addError ? 'true' : undefined} aria-describedby={addError ? 'new-country-err' : undefined}
        onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addCountry(); } }} />
      {#if addError}<p class="err pf-err" id="new-country-err">{addError}</p>{/if}
    </div>
    <button type="button" class="btn" onclick={addCountry}>Add country override</button>
  </div>

  <h3 class="pf-h3" id="wa-words">Which rule applies where</h3>
  <dl class="pf-words" aria-labelledby="wa-words">
    {#each lines as line (line.where)}
      <dt>{line.where}</dt><dd>{line.text}</dd>
    {/each}
  </dl>
  <p class="muted small">A country with its own override uses that override, even if it is also listed as a home country.</p>

  {#if hasRules}
    <details class="pf-entry">
      <summary><span class="pf-etitle">Other rules (employers, banned tools, summary wording)</span></summary>
      <div class="pf-body"><FieldNode {editor} path={['rules']} label="Rules" skip={['visa_label', 'home_countries', 'local_permit_countries', 'country_overrides']} level={1} /></div>
    </details>
  {/if}
</section>
