<script lang="ts">
  import { onMount } from 'svelte';
  import { screenCommands } from '../lib/commands.svelte';
  import type { KeyVerification, SettingsResponse, SetupCheck } from '../api/generated';
  import type { ApiClient } from '../api/types';
  import { shortcuts } from '../lib/shortcuts.svelte';
  import type { Theme, ThemeMode } from '../lib/theme.svelte';
  import '../styles/profile.css';

  let { api, theme }: { api: ApiClient; theme: Theme } = $props();

  let settings = $state<SettingsResponse | null>(null);
  let checks = $state<SetupCheck[] | null>(null);
  let error = $state<string | null>(null);
  let checksError = $state<string | null>(null);
  let checking = $state(false);
  let verifying = $state(false);
  let verification = $state<KeyVerification | null>(null);
  let verifyError = $state<string | null>(null);
  let live = $state('');

  const money = (usd: number) => `$${usd.toFixed(2)}`;
  const technical = $derived((checks ?? []).filter((c) => c.technical));
  const STATUS_WORD: Record<string, string> = { ok: 'OK', warn: 'Warning', fail: 'Problem' };
  const THEMES: { id: ThemeMode; label: string }[] = [
    { id: 'system', label: 'Follow system' },
    { id: 'light', label: 'Light' },
    { id: 'dark', label: 'Dark' },
  ];

  async function loadSettings(): Promise<void> {
    try { settings = await api.getSettings(); error = null; } catch (e) { error = e instanceof Error ? e.message : 'Settings could not be loaded.'; }
  }
  async function loadChecks(): Promise<void> {
    checking = true;
    try { checks = (await api.getSetupChecks()).checks; checksError = null; live = 'Setup checks updated.'; }
    catch (e) { checksError = e instanceof Error ? e.message : 'The setup checks could not run.'; }
    finally { checking = false; }
  }
  async function verify(): Promise<void> {
    verifying = true;
    verification = null;
    verifyError = null;
    live = 'Checking the key with the provider.';
    try {
      verification = await api.verifyKey();
      live = verification.state === 'verified' ? 'Key verified.' : verification.state === 'missing' ? 'No key is set.' : 'Key verification failed.';
    } catch (e) {
      verifyError = e instanceof Error ? e.message : 'The key could not be checked.';
      live = verifyError;
    } finally {
      verifying = false;
    }
  }

  onMount(() => {
    void loadSettings();
    void loadChecks();
    // The palette's "Verify key" (ACCEPTANCE.md "Shortcuts"): free, it generates nothing.
    return screenCommands.provide(() => [
      { id: 'verify-key', label: 'Verify key (free)', keywords: 'api key check provider', run: () => { document.getElementById('verify-key')?.focus(); void verify(); } },
      { id: 'setup-checks', label: 'Run the setup checks again', keywords: 'doctor settings', run: () => void loadChecks() },
    ]);
  });
</script>

<section class="view st" aria-labelledby="screen-title">
  <div>
    <h1 id="screen-title" tabindex="-1">Settings</h1>
    <p class="sub">What this install is set up to use. Provider, model, key and cost cap come from your configuration (.env); change them there.</p>
  </div>
  <p class="vh" role="status" aria-live="polite">{live}</p>

  {#if error}
    <div class="banner warn" role="alert"><span>Settings could not be loaded. {error}</span><button class="linkbtn" onclick={loadSettings}>Try again</button></div>
  {:else if !settings}
    <p class="muted" role="status">Loading settings</p>
  {:else}
    <section class="pf-card" aria-labelledby="prov-h">
      <h2 id="prov-h">Provider and model</h2>
      <dl class="st-dl">
        <dt>Provider</dt><dd>{settings.provider}</dd>
        <dt>Model</dt><dd class="num">{settings.model ?? 'Not set'}</dd>
        {#each Object.entries(settings.task_models) as [task, model] (task)}
          <dt>{task === 'cv' ? 'CV' : task === 'cover_letter' ? 'Cover letter' : 'Layout retry'}</dt><dd class="num">{model}</dd>
        {/each}
      </dl>
    </section>

    <section class="pf-card" aria-labelledby="cap-h">
      <h2 id="cap-h">Cost cap and prices</h2>
      <dl class="st-dl">
        <dt>Cost cap</dt>
        <dd>{#if settings.cost_cap.configured && settings.cost_cap.usd !== null && settings.cost_cap.usd !== undefined}<span class="num">{money(settings.cost_cap.usd)}</span> per run. A run stops after the call that reaches it.{:else}No cap is set. Set <span class="num">{settings.cost_cap.env_var}</span> in .env to add one.{/if}</dd>
        <dt>Price table</dt>
        <dd>
          {#if settings.price_freshness.verified_on}
            Verified on <span class="num">{settings.price_freshness.verified_on}</span>{#if settings.price_freshness.age_days !== null && settings.price_freshness.age_days !== undefined} ({settings.price_freshness.age_days} days ago){/if}.
          {:else}
            No verification date is recorded for {settings.provider}.
          {/if}
          {#if settings.price_freshness.stale}<b class="warnline"> Out of date: estimates may be wrong. </b>{/if}
          {#if settings.price_freshness.message}<span class="muted">{settings.price_freshness.message}</span>{/if}
        </dd>
      </dl>
    </section>

    <section class="pf-card" aria-labelledby="key-h">
      <h2 id="key-h">API key</h2>
      <p>
        Key for {settings.provider}:
        <b>{settings.key.state === 'present' ? 'present' : 'missing'}</b>
        <span class="muted">(the key itself is never shown; it lives in <span class="num">{settings.key.env_var}</span>)</span>
      </p>
      <div class="st-row">
        <button type="button" class="btn" id="verify-key" disabled={verifying} onclick={verify}>{verifying ? 'Verifying…' : 'Verify key (free)'}</button>
        <span class="muted small">Asks the provider whether the key works. Nothing is generated and nothing is billed.</span>
      </div>
      {#if verification}
        <div class="st-result {verification.state}" role="status">
          <b>{verification.state === 'verified' ? 'Verified.' : verification.state === 'missing' ? 'No key set.' : 'Verification failed.'}</b>
          {verification.detail}
          {#if verification.limit_remaining_usd !== null && verification.limit_remaining_usd !== undefined}
            Remaining limit on this key: <span class="num">{money(verification.limit_remaining_usd)}</span>.
          {/if}
          {#if verification.fix}<div class="st-fix">How to fix: {verification.fix}</div>{/if}
        </div>
      {/if}
      {#if verifyError}<div class="st-result failed" role="alert"><b>Verification could not run.</b> {verifyError}</div>{/if}
    </section>
  {/if}

  <section class="pf-card" aria-labelledby="chk-h">
    <h2 id="chk-h">Setup checks</h2>
    <p class="muted small">Local checks only. Warnings do not stop you from generating; a problem does.</p>
    {#if checksError}
      <div class="banner warn" role="alert"><span>The checks could not run. {checksError}</span></div>
    {:else if !checks}
      <p class="muted" role="status">Running checks</p>
    {:else}
      <ul class="st-checks">
        {#each checks as c (c.check)}
          <li data-status={c.status}>
            <span class="lead-text">{STATUS_WORD[c.status] ?? c.status}: {c.label || c.check}</span>
            {#if c.detail}<span style="overflow-wrap:anywhere">{c.detail}</span>{/if}
            {#if c.fix && c.status !== 'ok'}<span class="st-fix">How to fix: {c.fix}</span>{/if}
          </li>
        {/each}
      </ul>
      {#if technical.length}
        <!-- Exact local paths stay out of the main view (and out of screenshots) until asked for. -->
        <details class="st-tech">
          <summary>Technical details</summary>
          <p class="muted small">The checks' exact output, including folder locations on this computer.</p>
          <dl class="st-dl">
            {#each technical as c (c.check)}<dt>{c.label || c.check}</dt><dd class="num" style="overflow-wrap:anywhere;white-space:pre-line">{c.technical}</dd>{/each}
          </dl>
        </details>
      {/if}
    {/if}
    <p><button type="button" class="btn" disabled={checking} onclick={loadChecks}>{checking ? 'Checking…' : 'Run the checks again'}</button></p>
  </section>

  <section class="pf-card" aria-labelledby="kb-h">
    <h2 id="kb-h">Keyboard</h2>
    <div class="st-check">
      <input id="single-keys" type="checkbox" checked={!shortcuts.singleKeys} onchange={(e) => shortcuts.set(!e.currentTarget.checked)} aria-describedby="single-keys-d" />
      <div>
        <label for="single-keys">Turn off single-key shortcuts</label>
        <p id="single-keys-d" class="muted small">
          Stops the one-letter shortcuts everywhere: J, K, A, E, D and U on suggested additions, and ? for the shortcut list.
          Buttons, <kbd>Esc</kbd> and the command palette still work. Currently {shortcuts.singleKeys ? 'on' : 'off'}.
        </p>
      </div>
    </div>
  </section>

  <section class="pf-card" aria-labelledby="theme-h">
    <h2 id="theme-h">Theme</h2>
    <fieldset class="st-theme" style="border:1px solid var(--ctl);padding:0">
      <legend class="vh">Theme</legend>
      {#each THEMES as t (t.id)}
        <label><input type="radio" name="theme" value={t.id} checked={theme.mode === t.id} onchange={() => theme.set(t.id)} /> {t.label}</label>
      {/each}
    </fieldset>
  </section>
</section>
