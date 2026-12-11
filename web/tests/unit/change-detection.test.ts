import { describe, expect, it, vi } from 'vitest';
import { ApiError, CHANGED_ELSEWHERE_EVENT, createHttpApi } from '../../src/api/http';

// S5 (F8): the client sends back the content hashes it loaded, and a refused save is announced.

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const DETAIL = { job_id: 'j1', title: 'T', created_at: '', date_source: '', status: '', stage: 'in_progress',
  stage_version: 's1', versions: { application: 'a1', profile: 'p1' } };

function client(respond: (url: string, init?: RequestInit) => Response) {
  const calls: { url: string; body: unknown }[] = [];
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    return respond(url, init);
  });
  return { api: createHttpApi({ fetch: fetch as unknown as typeof globalThis.fetch }), calls };
}

describe('change detection across devices', () => {
  it('sends the loaded versions with accept, reject and the stage', async () => {
    const { api, calls } = client((url) => {
      if (url.endsWith('include_quality=true')) return json(200, DETAIL);
      if (url.endsWith('/stage')) return json(200, { stage: 'sent', stage_changed_at: 'x', stage_version: 's2' });
      if (url.endsWith('/accept')) return json(200, { accepted: [1] });
      return json(200, { rejected: [2] });
    });
    await api.getApplication('a', 'j1');
    await api.setApplicationStage('a', 'j1', 'sent');
    await api.setApplicationStage('a', 'j1', 'not_sending');
    await api.acceptClaim('a', 'j1', 1, null);
    await api.rejectClaim('a', 'j1', 2);
    expect(calls[1].body).toMatchObject({ stage: 'sent', expected_version: 's1' });
    expect(calls[2].body).toMatchObject({ expected_version: 's2' });
    expect(calls[3].body).toMatchObject({ expected_version: 'a1', expected_profile_version: 'p1' });
    // The accept changed the files: the next save is not checked against hashes it made stale.
    expect(calls[4].body).toMatchObject({ expected_version: null });
  });

  it('announces a save refused because the file changed on another device', async () => {
    const message = 'Changed on another device. Reload to see the newer version.';
    const { api } = client(() => json(409, { detail: { code: 'changed_elsewhere', message, problems: [] } }));
    const seen: string[] = [];
    const listener = (event: Event) => seen.push(String((event as CustomEvent).detail));
    addEventListener(CHANGED_ELSEWHERE_EVENT, listener);
    try {
      await expect(api.setApplicationStage('a', 'j1', 'sent')).rejects.toBeInstanceOf(ApiError);
    } finally {
      removeEventListener(CHANGED_ELSEWHERE_EVENT, listener);
    }
    expect(seen).toEqual([message]);
  });

  it('adds the other device notices to the status line', async () => {
    const { api, calls } = client((url) => url.includes('/devices')
      ? json(200, { notices: ['DESKTOP-AB12CD3 runs app version b.'] })
      : json(200, { month_label: 'December', month_spend_usd: 0, month_basis: 'none' }));
    const status = await api.getStatus('a', 'j1');
    expect(status.sync_notices).toEqual(['DESKTOP-AB12CD3 runs app version b.']);
    expect(calls.some((c) => c.url.endsWith('/devices?job_id=j1'))).toBe(true);
  });
});
