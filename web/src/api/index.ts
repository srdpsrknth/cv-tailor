import { createMockApi } from './mock';
import type { ApiClient } from './types';

export type { ApiClient, ProfileSummary, StatusLine } from './types';

/**
 * The one place the app chooses its API client. WP3 swaps the mock for a client
 * that calls /api/v2; nothing else in `src` needs to change.
 */
export function createApi(search: string = globalThis.location?.search ?? ''): ApiClient {
  const params = new URLSearchParams(search);
  const delay = Number(params.get('delay') ?? 0);
  return createMockApi({
    scenario: params.get('mock') ?? undefined,
    delayMs: Number.isFinite(delay) ? delay : 0,
    failRemember: params.get('failRemember') === '1',
  });
}
