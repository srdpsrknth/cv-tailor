import { createHttpApi } from './http';
import { createMockApi } from './mock';
import type { ApiClient } from './types';

export type { ApiClient, ProfileSummary, StatusLine, WorkspaceApi } from './types';
export { ApiError, createHttpApi } from './http';

/**
 * The one place the app chooses its API client. Since WP5 the real client (/api/v2 on the
 * same origin) is the default. The fixture mock is for tests and design work only:
 * `?api=mock`, or any `?mock=<scenario>`, selects it.
 */
export function createApi(search: string = globalThis.location?.search ?? ''): ApiClient {
  const params = new URLSearchParams(search);
  if (params.get('api') !== 'mock' && !params.has('mock')) return createHttpApi();
  const delay = Number(params.get('delay') ?? 0);
  return createMockApi({
    scenario: params.get('mock') ?? undefined,
    delayMs: Number.isFinite(delay) ? delay : 0,
    failRemember: params.get('failRemember') === '1',
  });
}
