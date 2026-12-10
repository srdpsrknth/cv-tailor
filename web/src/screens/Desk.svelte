<script lang="ts">
  import { onMount } from 'svelte';
  import type { ApplicationSummary, Desk } from '../api/generated';
  import type { ApiClient } from '../api/types';
  import Mark from '../components/library/Mark.svelte';
  import { buildNeeds, buildOlder, olderLabel, recentApplications, type NeedKind } from '../lib/desk';
  import { statusMark } from '../lib/librarymarks';
  import { STAGE_LABEL, stageMark, stageOf } from '../lib/stage';
  import { dateLabel } from '../lib/reviewdata';
  import { workspaceHref } from '../lib/routes';

  /**
   * The Desk (WP8): what is waiting for the candidate, setup problems and recent applications.
   * Everything comes from free, read-only routes. There are no totals or KPI tiles: a count appears only
   * where it tells the candidate what to do next. "Needs you" lists only in-progress applications; ones the
   * candidate marked sent or not sending never appear, and in-progress ones older than the server's
   * `older_after_days` sit in a collapsed "Older" group.
   */
  let { api, profileId, candidateName }: { api: ApiClient; profileId: string; candidateName: string } = $props();

  let desk = $state<Desk | null>(null);
  let apps = $state<ApplicationSummary[]>([]);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let appsError = $state<string | null>(null);

  const needs = $derived(desk ? buildNeeds(desk) : []);
  const older = $derived(desk ? buildOlder(desk) : []);
  const recent = $derived(recentApplications(apps, 5));

  async function load(): Promise<void> {
    loading = true;
    error = null;
    appsError = null;
    const [deskResult, appsResult] = await Promise.allSettled([api.getDesk(profileId), api.listApplications(profileId)]);
    if (deskResult.status === 'fulfilled') desk = deskResult.value;
    else error = deskResult.reason instanceof Error ? deskResult.reason.message : 'The Desk could not be loaded.';
    if (appsResult.status === 'fulfilled') apps = appsResult.value;
    else appsError = appsResult.reason instanceof Error ? appsResult.reason.message : 'Recent applications could not be loaded.';
    loading = false;
  }

  onMount(() => { void load(); });

  const ACTION: Record<NeedKind, string> = { suggestions: 'Review additions', stale: 'Review changes', answers: 'Open answers', conflict: 'Choose a version' };
  const SETUP_TITLE: Record<string, string> = { fail: 'Needs fixing', warn: 'Needs a look', unverified: 'Not verified' };
</script>

<section class="view desk" aria-labelledby="screen-title">
  <div class="wshead">
    <div>
      <h1 id="screen-title" tabindex="-1">Desk</h1>
      <p class="sub">What is waiting for you, {candidateName}, oldest first.</p>
    </div>
  </div>

  {#if loading}
    <p class="muted" role="status">Loading the Desk</p>
  {:else if error}
    <div class="banner warn" role="alert"><span>The Desk could not be loaded. {error}</span><button class="linkbtn" onclick={load}>Try again</button></div>
  {:else if desk}
    <div class="deskgrid">
      <div class="d-needs">
        <h2>Needs you</h2>
        {#if needs.length === 0}
          <div class="clear">
            <Mark shape="circle" tone="ok" />
            <div>
              <p class="t">Nothing is waiting for you.</p>
              <p class="d">No suggested additions to review, no stale applications, no unanswered portal questions and no sync conflicts.</p>
            </div>
          </div>
        {:else}
          <ul class="todo">
            {#each needs as need (need.id)}
              <li>
                <span class="glyph" aria-hidden="true">
                  {#if need.kind === 'suggestions'}<span class="balloon">S</span>
                  {:else if need.kind === 'stale' || need.kind === 'conflict'}<Mark shape="triangle" tone="warn" />
                  {:else}<Mark shape="ring" tone="ink" />{/if}
                </span>
                <div>
                  <div class="t">{need.title}</div>
                  <div class="d">{need.detail}</div>
                </div>
                <a class="btn" href={workspaceHref(need.job_id)} aria-label={`${ACTION[need.kind]}: ${need.company}`}>{ACTION[need.kind]}</a>
              </li>
            {/each}
          </ul>
        {/if}
        {#if older.length > 0}
          <details class="older">
            <summary>{olderLabel(older.length, desk.older_after_days ?? 30)}</summary>
            <p class="d">Still in progress, but created a while ago. Mark them sent or not sending in the Library to remove them from here.</p>
            <ul class="todo">
              {#each older as item (item.job_id)}
                <li>
                  <span class="glyph" aria-hidden="true"><Mark shape="ring" tone="muted" /></span>
                  <div>
                    <div class="t">{item.title}</div>
                    <div class="d">{item.detail}</div>
                  </div>
                  <a class="btn" href={workspaceHref(item.job_id)} aria-label={`Open application: ${item.company}`}>Open application</a>
                </li>
              {/each}
            </ul>
          </details>
        {/if}
      </div>

      <div class="d-setup">
        <h2>Setup</h2>
        {#if desk.setup.length === 0}
          <div class="clear">
            <Mark shape="circle" tone="ok" />
            <div>
              <p class="t">No setup problems found.</p>
              <p class="d">The key, profile, templates and PDF engine checks passed.</p>
            </div>
          </div>
        {:else}
          <ul class="todo">
            {#each desk.setup as item (item.id)}
              <li>
                <span class="glyph" aria-hidden="true"><Mark shape={item.status === 'fail' ? 'square' : item.status === 'warn' ? 'triangle' : 'ring'} tone={item.status === 'fail' ? 'bad' : item.status === 'warn' ? 'warn' : 'ink'} /></span>
                <div>
                  <div class="t"><span class="vh">{SETUP_TITLE[item.status]}: </span>{item.title}</div>
                  {#if item.detail}<div class="d">{item.detail}</div>{/if}
                  {#if item.fix}<div class="d">{item.fix}</div>{/if}
                </div>
                {#if item.status === 'unverified'}
                  <a class="btn" href="#settings">Verify key (free)</a>
                {:else}
                  <a class="btn" href="#settings">Open Settings</a>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}
      </div>

      <div class="d-recent">
        <h2>Recent applications</h2>
        {#if appsError}
          <div class="banner warn" role="alert"><span>Recent applications could not be loaded. {appsError}</span><button class="linkbtn" onclick={load}>Try again</button></div>
        {:else if recent.length === 0}
          <p class="muted">No applications are saved for {candidateName} yet.</p>
        {:else}
          <div class="tbl-wrap">
            <table class="recent">
              <caption class="vh">Most recent applications</caption>
              <thead class="vh"><tr><th scope="col">Company</th><th scope="col">Created</th><th scope="col">Status</th><th scope="col">Stage</th></tr></thead>
              <tbody>
                {#each recent as row (row.job_id)}
                  {@const sm = statusMark(row.status)}
                  <tr>
                    <th scope="row"><a href={workspaceHref(row.job_id)}>{row.company || row.job_id}</a><span class="role">{row.title}</span></th>
                    <td class="muted">{dateLabel(row.created_at)}</td>
                    <td><span class="st"><Mark shape={sm.shape} tone={sm.tone} />{row.status}</span></td>
                    <td><span class="st"><Mark shape={stageMark(stageOf(row)).shape} tone={stageMark(stageOf(row)).tone} />{STAGE_LABEL[stageOf(row)]}</span></td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
          <p class="more"><a href="#library">All applications in the Library</a></p>
        {/if}
        <p class="start"><a class="btn" href="#new">Start an application</a></p>
      </div>
    </div>
  {/if}
</section>

<style>
  .deskgrid { display: grid; grid-template-columns: minmax(0, 1fr); grid-template-areas: 'needs' 'recent' 'setup'; gap: 32px; align-items: start }
  .d-needs { grid-area: needs; min-width: 0 }
  .d-recent { grid-area: recent; min-width: 0 }
  .d-setup { grid-area: setup; min-width: 0 }
  /* Two columns up to 1599px, three from 1600px. A single column only where there is no room for two. */
  @container (min-width: 720px) {
    .deskgrid { grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr); grid-template-areas: 'needs recent' 'setup recent' }
  }
  @container (min-width: 1600px) {
    .deskgrid { grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 1fr); grid-template-areas: 'needs recent setup' }
  }
  h2 { margin-bottom: 12px }
  .todo { list-style: none; margin: 0; padding: 0; background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius) }
  .todo li { display: grid; grid-template-columns: 24px minmax(0, 1fr) auto; gap: 12px; padding: 16px; border-bottom: 1px solid var(--line); align-items: center }
  .todo li:last-child { border-bottom: 0 }
  .todo .t { font-weight: 600; overflow-wrap: anywhere }
  .todo .d { font-size: var(--text-sm); color: var(--muted); overflow-wrap: anywhere }
  .todo .btn { white-space: normal; text-align: left }
  @media (max-width: 480px) {
    .todo li { grid-template-columns: 24px minmax(0, 1fr) }
    .todo .btn { grid-column: 2 }
  }
  .glyph { display: grid; place-items: center }
  .balloon { width: 24px; height: 24px; font-size: 9px }
  .older { margin-top: 16px }
  .older summary { cursor: pointer; font-weight: 600; min-height: 32px; display: flex; align-items: center }
  .older summary:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px }
  .older > .d { font-size: var(--text-sm); color: var(--muted); margin: 4px 0 8px }
  .clear { display: flex; gap: 12px; align-items: flex-start; padding: 16px; background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius) }
  .clear p { margin: 0 }
  .clear .t { font-weight: 600 }
  .clear .d { color: var(--muted); font-size: var(--text-sm) }
  table.recent { min-width: 0 }
  table.recent th[scope='row'] { text-align: left; font-weight: 600; color: var(--ink); font-size: var(--text-sm); padding-block: 6px; height: auto }
  table.recent th[scope='row'] a { color: var(--signal); text-underline-offset: 3px; display: inline-flex; align-items: center; min-height: 24px }
  table.recent .role { display: block; font-weight: 400; color: var(--muted); font-size: var(--text-xs) }
  table.recent td { height: auto; padding-block: 6px }
  .st { display: inline-flex; align-items: center; gap: 8px }
  .more { font-size: var(--text-sm); margin-top: 8px }
  .more a { color: var(--signal); text-underline-offset: 3px }
  table.recent tbody tr:last-child th { border-bottom: 0 }
  .start { margin-top: 16px }
  @media (max-width: 560px) { table.recent :is(th, td) { padding: 6px 8px } }
</style>
