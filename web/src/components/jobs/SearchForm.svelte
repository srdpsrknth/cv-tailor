<script lang="ts">
  import { LIMIT_MAX, LIMIT_MIN, validateForm, type FormValues } from '../../lib/jobs';

  let {
    values = $bindable(),
    searching,
    countryError,
    onsearch,
  }: { values: FormValues; searching: boolean; countryError: string | null; onsearch: () => void } = $props();

  let tried = $state(false);
  const errors = $derived(validateForm(values));
  const limitError = $derived(tried ? errors.limit : undefined);

  function submit(event: SubmitEvent): void {
    event.preventDefault();
    tried = true;
    if (errors.limit) return;
    onsearch();
  }
</script>

<form class="jobs-form" onsubmit={submit} novalidate aria-labelledby="jobs-form-h">
  <h2 id="jobs-form-h" class="vh">Search</h2>
  <div class="jobs-fields">
    <div class="f">
      <label for="jobs-keywords">Keywords</label>
      <input id="jobs-keywords" type="text" bind:value={values.keywords} autocomplete="off" aria-describedby="jobs-keywords-help" />
      <p id="jobs-keywords-help" class="muted small">Every word must appear in the posting.</p>
    </div>
    <div class="f">
      <label for="jobs-country">Country</label>
      <input
        id="jobs-country"
        type="text"
        bind:value={values.country}
        autocomplete="off"
        aria-invalid={countryError ? 'true' : undefined}
        aria-describedby={countryError ? 'jobs-country-err' : 'jobs-country-help'}
      />
      {#if countryError}
        <p id="jobs-country-err" class="err">{countryError}</p>
      {:else}
        <p id="jobs-country-help" class="muted small">A name or code, such as Germany or DE. Empty means any.</p>
      {/if}
    </div>
    <div class="f">
      <label for="jobs-city">City</label>
      <input id="jobs-city" type="text" bind:value={values.city} autocomplete="off" />
    </div>
    <div class="f">
      <label for="jobs-limit">Maximum results</label>
      <input
        id="jobs-limit"
        type="number"
        inputmode="numeric"
        min={LIMIT_MIN}
        max={LIMIT_MAX}
        value={values.limit}
        oninput={(event) => { values.limit = event.currentTarget.value; }}
        aria-invalid={limitError ? 'true' : undefined}
        aria-describedby={limitError ? 'jobs-limit-err' : undefined}
      />
      {#if limitError}<p id="jobs-limit-err" class="err">{limitError}</p>{/if}
    </div>
  </div>
  <div class="jobs-checks">
    <label class="check"><input type="checkbox" bind:checked={values.remote} /> Remote only</label>
    <label class="check"><input type="checkbox" bind:checked={values.includeIneligible} /> Also show postings I am not eligible for</label>
  </div>
  <div class="jobs-submit">
    <button class="btn primary" type="submit" disabled={searching} aria-disabled={searching}>{searching ? 'Searching' : 'Search jobs'}</button>
    <p class="muted small">Free. Reads public job boards and uses no AI model. It can take a minute.</p>
  </div>
</form>
