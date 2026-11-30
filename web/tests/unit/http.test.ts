import { describe, expect, it, vi } from 'vitest';
import { ApiError, CLIENT_HEADER, createHttpApi } from '../../src/api/http';
import { createApi } from '../../src/api';

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

describe('createHttpApi', () => {
  it('maps the wire profile list to the shell type', async () => {
    const fetch = vi.fn(async () =>
      json(200, [
        { id: 'a', name: 'A', usable: true, unusable_reason: null, roles: 1, label: 'A' },
        { id: 'b', name: '', usable: false, unusable_reason: 'invalid', roles: 0, label: 'b' },
      ]),
    );
    const api = createHttpApi({ fetch });
    expect(await api.listProfiles()).toEqual([
      { id: 'a', name: 'A', usable: true },
      { id: 'b', name: '', usable: false, unusable_reason: 'invalid' },
    ]);
    expect(fetch).toHaveBeenCalledWith('/api/v2/profiles', expect.objectContaining({ method: 'GET' }));
  });

  it('sends the client header on writes only', async () => {
    const fetch = vi.fn(async (_url: string, _init?: RequestInit) => json(200, { saved: true, warning: null }));
    const api = createHttpApi({ fetch: fetch as unknown as typeof globalThis.fetch });
    await api.rememberProfile('a');
    const init = fetch.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>)[CLIENT_HEADER]).toBe('1');
    expect(init.body).toBe(JSON.stringify({ profile_id: 'a' }));

    fetch.mockResolvedValueOnce(json(200, { profile_id: null }));
    await api.getRememberedProfile();
    const read = fetch.mock.calls[1][1] as RequestInit;
    expect((read.headers as Record<string, string>)[CLIENT_HEADER]).toBeUndefined();
  });

  it('rejects when the preference could not be written', async () => {
    const api = createHttpApi({ fetch: async () => json(200, { saved: false, warning: 'disk full' }) });
    await expect(api.rememberProfile('a')).rejects.toThrow('disk full');
  });

  it('turns an error body into an ApiError with code and problems', async () => {
    const api = createHttpApi({
      fetch: async () =>
        json(428, { detail: { code: 'confirm_paid_required', message: 'Confirm it.', problems: [] } }),
    });
    const error = await api.startRun('a', { job_description: 'x', confirm_paid: false }).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(428);
    expect(error.code).toBe('confirm_paid_required');
  });

  it('closes the event stream after the terminal event and passes `after` for reattach', () => {
    const listeners: Record<string, (event: MessageEvent) => void> = {};
    const close = vi.fn();
    let opened = '';
    const api = createHttpApi({
      fetch: async () => json(200, {}),
      eventSource: (url) => {
        opened = url;
        return {
          addEventListener: (type: string, fn: (event: MessageEvent) => void) => (listeners[type] = fn),
          close,
        } as unknown as EventSource;
      },
    });
    const seen: string[] = [];
    api.subscribeRun('a', 'r1', (event) => seen.push(event.type), { after: 4 });
    expect(opened).toBe('/api/v2/profiles/a/runs/r1/events?after=4');
    listeners.stage(new MessageEvent('stage', { data: JSON.stringify({ type: 'stage', seq: 5, at: '' }) }));
    expect(close).not.toHaveBeenCalled();
    listeners.done(new MessageEvent('done', { data: JSON.stringify({ type: 'done', seq: 6, at: '' }) }));
    expect(seen).toEqual(['stage', 'done']);
    expect(close).toHaveBeenCalled();
  });

  it('is the default since WP5; the mock needs ?api=mock or a ?mock= scenario', async () => {
    // Only the real client has the generic `request`; the mock serves fixtures and also streams runs.
    expect('request' in createApi('')).toBe(true);
    expect('request' in createApi('?api=v2')).toBe(true);
    for (const search of ['?api=mock', '?mock=single']) {
      const mock = createApi(search);
      expect('request' in mock).toBe(false);
      expect((await mock.listProfiles()).length).toBeGreaterThan(0);
    }
  });
});
