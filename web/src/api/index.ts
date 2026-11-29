import { createHttpApi } from './http';
import { createMockApi } from './mock';
import type { ApiClient } from './types';

export type { ApiClient, ProfileSummary, StatusLine } from './types';
export { ApiError, createHttpApi } from './http';

/**
 * The one place the app chooses its API client. The mock stays the default until WP5
 * switches over; `?api=v2` selects the real client that calls /api/v2 on the same origin.
 */
export function createApi(search: string = globalThis.location?.search ?? ''): ApiClient {
  const params = new URLSearchParams(search);
  if (params.get('api') === 'v2') return createHttpApi();
  const delay = Number(params.get('delay') ?? 0);
  return createMockApi({
    scenario: params.get('mock') ?? undefined,
    delayMs: Number.isFinite(delay) ? delay : 0,
    failRemember: params.get('failRemember') === '1',
  });
}
