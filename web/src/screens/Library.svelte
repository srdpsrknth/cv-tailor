<script lang="ts">
  import { onMount } from 'svelte';
  import type { ApplicationSummary } from '../api/generated';
  import type { WorkspaceApi } from '../api/types';
  import { dateLabel } from '../lib/reviewdata';
  import { workspaceHref } from '../lib/routes';

  /** Minimal library (WP5): every saved application, each linking into its workspace. WP8 adds sort, filter and preview. */
  let { api, profileId, candidateName }: { api: WorkspaceApi; profileId: string; candidateName: string } = $props();

  let rows = $state<ApplicationSummary[]>([]);
  let loading = $state(true);
  let error = $state<string | null>(null);

  async function load(): Promise<void> {
    loading = true;
    error = null;
    try {
      const list = await api.listApplications(profileId);
      rows = [...list].sort((a, b) => b.created_at.localeCompare(a.created_at));
    } catch (e) {
      error = e instanceof Error ? e.message : 'The library could not be loaded.';
    } finally {
      loading = false;
    }
  }

  onMount(() => { void load(); });
</script>

<section class="view lib" aria-labelledby="screen-title">
  <div class="wshead">
    <div>
      <h1 id="screen-title" tabindex="-1">Library</h1>
      <p class="sub">Every application saved for {candidateName}. Open one to review its suggested additions and documents.</p>
    </div>
  </div>
  {#if loading}
    <p class="muted" role="status">Loading applications</p>
  {:else if error}
    <div class="banner warn" role="alert"><span>The library could not be loaded. {error}</span><button class="linkbtn" onclick={load}>Try again</button></div>
  {:else if rows.length === 0}
    <div class="stub">
      <p>No applications are saved for {candidateName} yet.</p>
      <p><a class="btn primary" href="#new">Start a new application</a></p>
    </div>
  {:else}
    <div class="tbl-wrap">
      <table class="lib-table">
        <caption class="vh">Saved applications, newest first</caption>
        <thead><tr><th scope="col">Company</th><th scope="col">Role</th><th scope="col">Created</th><th scope="col">Status</th><th scope="col" class="n">Documents</th></tr></thead>
        <tbody>
          {#each rows as row (row.job_id)}
            <tr>
              <td><a href={workspaceHref(row.job_id)}>{row.company || row.job_id}</a></td>
              <td>{row.title}</td>
              <td class="muted">{dateLabel(row.created_at)}{row.date_source === 'recorded' ? '' : ' (folder date)'}</td>
              <td>{row.status}</td>
              <td class="n">{row.artifacts?.length ?? 0}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</section>
