import type { JobResult, JobsSearchRequest, JobsSearchResponse } from './generated';
import { ApiError } from './http';
import type { JobsApi } from './types';

const SAMPLE_NOTICE =
  'These results come from a small built-in list of sample employer boards, not from a search of the whole job market. Choosing your own sources is planned.';

function result(n: number, over: Partial<JobResult> & { title: string; company: string; source: string; sample: boolean }): JobResult {
  const { title, company, source, sample, ...rest } = over;
  return {
    job: { title, company, url: `https://example.test/${source}/${n}`, location_raw: 'Berlin, Germany', remote: 'hybrid', posted_at: '2026-11-20T00:00:00+00:00', description: `Synthetic posting ${n}.` },
    key: `k${n}`,
    source,
    source_label: sample ? `${source} (sample)` : source,
    is_sample: sample,
    match_count: 2,
    eligibility: 'eligible',
    evidence: [{ reason: 'title_keyword', detail: 'Title mentions "analytics"', terms: ['analytics'] }],
    blockers: [],
    unknowns: [],
    unmatched_keywords: [],
    explanation: [],
    has_description: true,
    duplicates: [],
    expiry: { status: 'new', reason: 'Seen for the first time', is_live: true },
    handoff: { job_description: `Synthetic posting ${n}.`, company, role: title, work_country: 'DE', provenance: { url: `https://example.test/${source}/${n}`, source, posted_at: '2026-11-20T00:00:00+00:00', transferred_at: null } },
    ...rest,
  };
}

/** Fixture job search for `?api=mock` and design work. No network, synthetic postings only. */
export function createJobsMock(wait: () => Promise<void>): JobsApi {
  return {
    async getJobDefaults() {
      await wait();
      return { keywords: 'analytics', country: 'Germany', city: '', remote: false, limit: 50 };
    },
    async searchJobs(_profileId: string, body: JobsSearchRequest): Promise<JobsSearchResponse> {
      await wait();
      if ((body.country ?? '').toLowerCase() === 'atlantis') {
        throw new ApiError(400, 'bad_request', 'Unknown search country. Supply a supported country name or code.');
      }
      const results = [
        result(1, { title: 'Analytics Engineer', company: 'Nordwind Analytics', source: 'lever', sample: true }),
        result(2, { title: 'SQL Analyst', company: 'Real Co', source: 'arbeitnow', sample: false, eligibility: 'uncertain', blockers: [{ blocker: 'language', severity: 'uncertain', detail: 'German level not stated' }] }),
      ];
      return {
        query: {}, jobs_read: 3, results,
        failures: [{ source: 'personio', label: 'Personio (sample)', is_sample: true, message: 'HTTP 503 from the board' }],
        notes: [], duplicates_removed: 1, expiry_counts: { new: 2 }, not_shown: 0, any_sample: true, sample_notice: SAMPLE_NOTICE,
      };
    },
    async getJobSources() {
      await wait();
      return {
        sources: [
          { name: 'softgarden', label: 'Softgarden (sample)', is_sample: true, description: 'Reads a few example employer boards that ship with the app. Your own employers are not included.' },
          { name: 'arbeitnow', label: 'Arbeitnow', is_sample: false, description: 'A public job feed.' },
        ],
        sample_notice: SAMPLE_NOTICE,
        customisable: false,
      };
    },
  };
}
