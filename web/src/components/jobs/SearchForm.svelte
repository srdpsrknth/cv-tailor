<script lang="ts">
  import type { Labelled } from '../../api/generated';
  import { validateForm, type FormValues } from '../../lib/jobs';

  /** The search form (WP7a): the ADR 0033 query grammar and filters. The server checks the query and country. */
  let {
    values = $bindable(),
    seniorityOptions,
    pageSizeMax,
    busy,
    fieldErrors,
    onsearch,
  }: {
    values: FormValues;
    seniorityOptions: Labelled[];
    pageSizeMax: number;
    busy: boolean;
    fieldErrors: { query?: string | null; country?: string | null };
    onsearch: () => void;
  } = $props();

  let tried = $state(false);
  const errors = $derived(validateForm(values, pageSizeMax));
  const limitError = $derived(tried ? errors.limit : undefined);

  function submit(event: SubmitEvent): void {
    event.preventDefault();
    tried = true;
    if (errors.limit) {
      document.getElementById('jobs-limit')?.focus();
      return;
    }
    onsearch();
  }

  function toggleLevel(level: string, on: boolean): void {
    values.seniority = on ? [...values.seniority, level] : values.seniority.filter((v) => v !== level);
  }
</script>

<form class="jobs-form" onsubmit={submit} novalidate aria-labelledby="jobs-form-h">
  <h2 id="jobs-form-h" class="vh">Search</h2>
  <div class="f jobs-query">
    <label for="jobs-query">Query</label>
    <input
      id="jobs-query"
      type="text"
      bind:value={values.query}
      autocomplete="off"
      spellcheck="false"
      aria-invalid={fieldErrors.query ? 'true' : undefined}
      aria-describedby={fieldErrors.query ? 'jobs-query-err jobs-query-help' : 'jobs-query-help'}
    />
    {#if fieldErrors.query}<p id="jobs-query-err" class="err">{fieldErrors.query}</p>{/if}
    <details class="jobs-help" id="jobs-query-help">
      <summary>How to write a query</summary>
      <ul>
        <li><code>data analyst</code>: both words, anywhere in the posting.</li>
        <li><code>"analytics engineer"</code>: the exact phrase.</li>
        <li><code>dbt OR looker</code>: either one. <code>OR</code> is in capitals.</li>
        <li><code>-intern</code>: leave out postings with this word.</li>
        <li><code>title:analyst</code>: the word must be in the job title.</li>
      </ul>
    </details>
  </div>

  <div class="jobs-fields">
    <div class="f">
      <label for="jobs-country">Country</label>
      <input
        id="jobs-country"
        type="text"
        bind:value={values.country}
        autocomplete="off"
        aria-invalid={fieldErrors.country ? 'true' : undefined}
        aria-describedby={fieldErrors.country ? 'jobs-country-err' : 'jobs-country-help'}
      />
      {#if fieldErrors.country}
        <p id="jobs-country-err" class="err">{fieldErrors.country}</p>
      {:else}
        <p id="jobs-country-help" class="muted small">A name or code, such as Germany or DE. Empty means any.</p>
      {/if}
    </div>
    <div class="f">
      <label for="jobs-city">City</label>
      <input id="jobs-city" type="text" bind:value={values.city} autocomplete="off" />
    </div>
    <div class="f">
      <label for="jobs-limit">Results per page</label>
      <input
        id="jobs-limit"
        type="number"
        inputmode="numeric"
        min="1"
        max={pageSizeMax}
        value={values.limit}
        oninput={(event) => { values.limit = event.currentTarget.value; }}
        aria-invalid={limitError ? 'true' : undefined}
        aria-describedby={limitError ? 'jobs-limit-err' : undefined}
      />
      {#if limitError}<p id="jobs-limit-err" class="err">{limitError}</p>{/if}
    </div>
  </div>

  <div class="jobs-filters">
    <fieldset class="jobs-group">
      <legend>Posting</legend>
      <label class="check"><input type="checkbox" bind:checked={values.titleOnly} /> Query in the job title only</label>
      <label class="check"><input type="checkbox" bind:checked={values.remoteOnly} /> Remote only</label>
      <label class="check"><input type="checkbox" bind:checked={values.englishOnly} /> Postings in English only</label>
    </fieldset>
    <fieldset class="jobs-group">
      <legend>Also show</legend>
      <label class="check"><input type="checkbox" bind:checked={values.includeUncertainLocations} /> Postings whose location is uncertain</label>
      <label class="check"><input type="checkbox" bind:checked={values.includeCheck} /> Postings marked “check first”</label>
      <label class="check"><input type="checkbox" bind:checked={values.showIneligible} /> Postings I am not eligible for</label>
    </fieldset>
    <fieldset class="jobs-group jobs-levels">
      <legend>Seniority <span class="muted small">(none ticked means any)</span></legend>
      <div class="jobs-level-grid">
        {#each seniorityOptions as option (option.value)}
          <label class="check">
            <input type="checkbox" checked={values.seniority.includes(option.value)} onchange={(e) => toggleLevel(option.value, e.currentTarget.checked)} />
            {option.label}
          </label>
        {/each}
      </div>
    </fieldset>
  </div>

  <div class="jobs-submit">
    <button class="btn primary" type="submit" disabled={busy}>{busy ? 'Searching' : 'Search jobs'}</button>
    <label class="check small-check"><input type="checkbox" bind:checked={values.refresh} /> Read every board again, not the copy from the last few minutes</label>
    <p class="muted small">Free. Reads this candidate's job boards and uses no AI model.</p>
  </div>
</form>
