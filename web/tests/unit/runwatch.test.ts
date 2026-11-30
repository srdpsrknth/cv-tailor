/**
 * A dropped event stream never leaves a run screen spinning (lib/runwatch.ts, WP12 review fix).
 */
import { render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import type { RunEvent, RunStatus } from '../../src/api/generated';
import { ApiError } from '../../src/api/http';
import RunContact from '../../src/components/workspace/RunContact.svelte';
import { watchRun, type RunWatchApi, type WatchState } from '../../src/lib/runwatch';

const ev = (seq: number, type = 'stage'): RunEvent => ({ type, seq, at: '', stage: 'drafting_cv', label: `step ${seq}` });

/** A fake server: the test pushes events into the open stream, drops it, and answers runStatus. */
function fakeServer() {
  const streams: { after: number; push: (e: RunEvent) => void; drop: () => void; open: boolean }[] = [];
  let status: () => Promise<RunStatus> = async () => { throw new TypeError('Failed to fetch'); };
  const api: RunWatchApi = {
    subscribeRun(_p, _r, onEvent, options = {}) {
      const stream = { after: options.after ?? 0, open: true, push: (e: RunEvent) => { if (stream.open) onEvent(e); }, drop: () => { if (stream.open) options.onError?.(new Event('error')); } };
      streams.push(stream);
      return { close: () => { stream.open = false; } };
    },
    runStatus: () => status(),
  };
  return { api, streams, answer: (fn: () => Promise<RunStatus>) => { status = fn; } };
}

const running = (events: RunEvent[]): RunStatus => ({ run_id: 'r', profile_id: 'p', state: 'running', created_at: '', cancel_requested: false, last_seq: events.length, events });
const timers = () => {
  const queue: (() => void)[] = [];
  return { queue, setTimer: (fn: () => void) => { queue.push(fn); return queue.length; }, clearTimer: () => {}, next: async () => { queue.shift()?.(); await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); } };
};

describe('watchRun', () => {
  it('reattaches after a drop from the last event seen, replays what it missed, and finishes', async () => {
    const server = fakeServer();
    const clock = timers();
    const seen: number[] = [];
    const states: WatchState[] = [];
    watchRun(server.api, 'p', 'r', { onEvent: (e) => seen.push(e.seq), onState: (s) => states.push(s) }, clock);
    server.streams[0].push(ev(1));
    server.streams[0].push(ev(2));
    server.streams[0].drop(); // the connection drops mid-run
    expect(states.at(-1)).toBe('reconnecting');
    server.answer(async () => running([ev(1), ev(2), ev(3)])); // event 3 happened while we were away
    await clock.next();
    expect(seen).toEqual([1, 2, 3]);
    expect(states.at(-1)).toBe('live');
    expect(server.streams[1].after).toBe(3); // followed again from the last event seen, nothing twice
    server.streams[1].push(ev(4, 'done'));
    expect(seen).toEqual([1, 2, 3, 4]);
    expect(states.at(-1)).toBe('finished');
  });

  it('a run that finished while the stream was down ends with its terminal event', async () => {
    const server = fakeServer();
    const clock = timers();
    const seen: string[] = [];
    watchRun(server.api, 'p', 'r', { onEvent: (e) => seen.push(e.type), onState: () => {} }, clock);
    server.streams[0].drop();
    server.answer(async () => ({ ...running([ev(1), ev(2, 'done')]), state: 'finished' }));
    await clock.next();
    expect(seen).toEqual(['stage', 'done']);
    expect(server.streams).toHaveLength(1); // nothing left to follow
  });

  it('says "unreachable" after the retries, never spins, and "Check status" tries again', async () => {
    const server = fakeServer();
    const clock = timers();
    const states: WatchState[] = [];
    const watch = watchRun(server.api, 'p', 'r', { onEvent: () => {}, onState: (s) => states.push(s) }, { ...clock, maxTries: 3 });
    server.streams[0].drop();
    for (let i = 0; i < 3; i += 1) await clock.next(); // the server never answers
    expect(states.at(-1)).toBe('unreachable');
    expect(clock.queue).toHaveLength(0); // no more automatic retries
    server.answer(async () => running([ev(1)]));
    await watch.check();
    expect(states.at(-1)).toBe('live');
  });

  it('a run the server no longer knows (404 after a restart) is reported as lost', async () => {
    const server = fakeServer();
    const clock = timers();
    const states: WatchState[] = [];
    watchRun(server.api, 'p', 'r', { onEvent: () => {}, onState: (s) => states.push(s) }, clock);
    server.streams[0].drop();
    server.answer(async () => { throw new ApiError(404, 'unknown_run', 'No such run.'); });
    await clock.next();
    expect(states.at(-1)).toBe('lost');
  });
});

describe('RunContact', () => {
  it('shows an honest state with "Check status" and a way to the Library, never a bare spinner', async () => {
    const check = vi.fn();
    const { rerender } = render(RunContact, { state: 'unreachable', onCheck: check });
    expect(screen.getByRole('alert')).toHaveTextContent(/not answering, so this run's progress is unknown/);
    screen.getByRole('button', { name: 'Check status' }).click();
    expect(check).toHaveBeenCalledOnce();
    expect(screen.getByRole('link', { name: 'Open the Library' })).toHaveAttribute('href', '#library');
    await rerender({ state: 'lost', onCheck: check });
    expect(screen.getByRole('alert')).toHaveTextContent(/no longer knows this run/);
    await rerender({ state: 'live', onCheck: check });
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
