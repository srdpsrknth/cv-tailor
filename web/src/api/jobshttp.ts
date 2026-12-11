import type {
  JobSearchDefaults, JobSearchPage, JobSearchStart, JobSourcesView, SavedSearchCreate, SavedSearchesView,
  SearchEvent, SearchRunStatus, SearchStarted, SourceImportPreview, SourceSpec, SourceValidation,
  CatalogueAdded, CatalogueView, CoverageView, JobTargetsView,
} from './generated';
import type { JobsApi } from './types';

type Request = <T>(method: string, path: string, body?: unknown) => Promise<T>;

/** Event types a job search sends over SSE (WP7a, `routes_jobs.py`). */
export const SEARCH_EVENT_TYPES = ['start', 'board', 'done', 'failed', 'cancelled'] as const;
const TERMINAL = new Set(['done', 'failed', 'cancelled']);

/** The Jobs screen's calls (WP7a). Kept apart from http.ts so that file takes a one-line change. */
export function createJobsHttp(request: Request, base: string, openEvents: (url: string) => EventSource): JobsApi {
  const enc = encodeURIComponent;
  const p = (profileId: string) => `/profiles/${enc(profileId)}/jobs`;
  const revision = (value: string | null) => (value === null ? '' : `?expected_revision=${enc(value)}`);
  return {
    getJobDefaults: (profileId) => request<JobSearchDefaults>('GET', `${p(profileId)}/defaults`),
    startJobSearch: (profileId, body: JobSearchStart) => request<SearchStarted>('POST', `${p(profileId)}/searches`, body),
    subscribeJobSearch(profileId, runId, onEvent, options = {}) {
      const query = options.after ? `?after=${options.after}` : '';
      const source = openEvents(`${base}${p(profileId)}/searches/${enc(runId)}/events${query}`);
      const handle = (message: MessageEvent) => {
        const event = JSON.parse(message.data) as SearchEvent;
        onEvent(event);
        if (TERMINAL.has(event.type)) source.close();
      };
      for (const type of SEARCH_EVENT_TYPES) source.addEventListener(type, handle as EventListener);
      if (options.onError) source.addEventListener('error', options.onError);
      return { close: () => source.close() };
    },
    jobSearchStatus: (profileId, runId) => request<SearchRunStatus>('GET', `${p(profileId)}/searches/${enc(runId)}`),
    async cancelJobSearch(profileId, runId) {
      await request('POST', `${p(profileId)}/searches/${enc(runId)}/cancel`);
    },
    jobSearchResults: (profileId, runId, cursor) =>
      request<JobSearchPage>('GET', `${p(profileId)}/searches/${enc(runId)}/results${cursor ? `?cursor=${enc(cursor)}` : ''}`),
    listJobSources: (profileId) => request<JobSourcesView>('GET', `${p(profileId)}/sources`),
    validateJobSource: (profileId, source: SourceSpec) => request<SourceValidation>('POST', `${p(profileId)}/sources/validate`, source),
    addJobSource: (profileId, source, expectedRevision) =>
      request<JobSourcesView>('POST', `${p(profileId)}/sources`, { source, expected_revision: expectedRevision }),
    setJobSourceEnabled: (profileId, sourceId, enabled, expectedRevision) =>
      request<JobSourcesView>('PATCH', `${p(profileId)}/sources/${enc(sourceId)}`, { enabled, expected_revision: expectedRevision }),
    removeJobSource: (profileId, sourceId, expectedRevision) =>
      request<JobSourcesView>('DELETE', `${p(profileId)}/sources/${enc(sourceId)}${revision(expectedRevision)}`),
    previewJobSourceImport: (profileId, text) => request<SourceImportPreview>('POST', `${p(profileId)}/sources/import/preview`, { text }),
    importJobSources: (profileId, text, expectedRevision) =>
      request<JobSourcesView>('POST', `${p(profileId)}/sources/import`, { text, expected_revision: expectedRevision }),
    getJobCatalogue(profileId, filters = {}) {
      const query = Object.entries(filters).filter(([, v]) => v).map(([k, v]) => `${k}=${enc(String(v))}`).join('&');
      return request<CatalogueView>('GET', `${p(profileId)}/catalogue${query ? `?${query}` : ''}`);
    },
    addCatalogueBoards: (profileId, ids, expectedRevision) =>
      request<CatalogueAdded>('POST', `${p(profileId)}/catalogue/add`, { ids, expected_revision: expectedRevision }),
    getJobTargets: (profileId) => request<JobTargetsView>('GET', `${p(profileId)}/targets`),
    saveJobTargets: (profileId, domains, markets, expectedRevision) =>
      request<JobTargetsView>('PUT', `${p(profileId)}/targets`, { domains, markets, expected_revision: expectedRevision }),
    getJobCoverage: (profileId) => request<CoverageView>('GET', `${p(profileId)}/coverage`),
    listSavedSearches: (profileId) => request<SavedSearchesView>('GET', `${p(profileId)}/saved-searches`),
    createSavedSearch: (profileId, body: SavedSearchCreate) => request<SavedSearchesView>('POST', `${p(profileId)}/saved-searches`, body),
    deleteSavedSearch: (profileId, searchId, expectedRevision) =>
      request<SavedSearchesView>('DELETE', `${p(profileId)}/saved-searches/${enc(searchId)}${revision(expectedRevision)}`),
  };
}
