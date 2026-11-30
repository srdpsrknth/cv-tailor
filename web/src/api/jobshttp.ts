import type { JobSearchDefaults, JobsSearchRequest, JobsSearchResponse, SourcesResponse } from './generated';
import type { JobsApi } from './types';

type Request = <T>(method: string, path: string, body?: unknown) => Promise<T>;

/** The Jobs screen's calls (WP11). Kept apart from http.ts so that file takes a one-line change. */
export function createJobsHttp(request: Request): JobsApi {
  const p = (profileId: string) => `/profiles/${encodeURIComponent(profileId)}`;
  return {
    getJobDefaults: (profileId) => request<JobSearchDefaults>('GET', `${p(profileId)}/jobs/defaults`),
    searchJobs: (profileId, body: JobsSearchRequest) => request<JobsSearchResponse>('POST', `${p(profileId)}/jobs/search`, body),
    getJobSources: () => request<SourcesResponse>('GET', '/jobs/sources'),
  };
}
