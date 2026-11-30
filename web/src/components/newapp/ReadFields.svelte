<script lang="ts">
  import type { NewAppStore } from '../../lib/newapp.svelte';

  let { store }: { store: NewAppStore } = $props();

  const reading = $derived(store.reading);
  const rule = $derived(store.rule);
  const hasText = $derived(store.text.trim() !== '');

  function origin(field: 'company' | 'role'): string {
    if (!hasText || !reading) return '';
    const read = reading[field];
    if (!read) return 'Not found in the posting. Type it in.';
    return store[field] === read ? 'Read from the posting. Check it.' : 'Changed by you.';
  }
  const countryHelp = $derived(
    reading?.work_country && store.country === reading.work_country
      ? 'Named in the posting. Where you would work, not where the company is based.'
      : 'Where you would work, not where the company is based. Pick one from your profile or type another.',
  );
</script>

<div class="na-block">
  <h2>Read from the posting</h2>
  <div class="na-two">
    <div class="f">
      <label for="np-company">Company</label>
      <input id="np-company" value={store.company} oninput={(e) => store.setField('company', e.currentTarget.value)} autocomplete="off" aria-describedby="np-company-help" />
      <span class="help" id="np-company-help">{origin('company')}</span>
    </div>
    <div class="f">
      <label for="np-role">Role</label>
      <input id="np-role" value={store.role} oninput={(e) => store.setField('role', e.currentTarget.value)} autocomplete="off" aria-describedby="np-role-help" />
      <span class="help" id="np-role-help">{origin('role')}</span>
    </div>
  </div>
  <div class="f">
    <label for="np-country">Country of employment</label>
    <input id="np-country" list="np-countries" value={store.country} oninput={(e) => store.setCountry(e.currentTarget.value)} autocomplete="off" aria-describedby="np-country-help np-rule" />
    <datalist id="np-countries">
      {#each store.options?.countries ?? [] as option (option.name)}
        <option value={option.name}>{option.source === 'profile' ? 'In your profile' : ''}</option>
      {/each}
    </datalist>
    <span class="help" id="np-country-help">{countryHelp}</span>
  </div>
  <div class="na-rule" id="np-rule" role="status" aria-live="polite" aria-atomic="true" data-kind={rule?.kind ?? 'none'}>
    {#if rule && store.country.trim() !== ''}
      <b>{rule.headline}.</b>
      <span>{rule.cv} {rule.letter}</span>
      {#if rule.basis}<span class="na-basis">Basis in your profile: {rule.basis}.</span>{/if}
      {#if rule.guidance}<span class="na-basis">Tailoring note: {rule.guidance}</span>{/if}
    {:else}
      <b>No country chosen.</b>
      <span>Work authorization is left out of both documents until you pick the country of employment. The rule comes from your profile.</span>
    {/if}
  </div>
</div>
