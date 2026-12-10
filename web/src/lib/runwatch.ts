/**
 * Follow a paid run's event stream and survive a dropped connection (WP12).
 *
 * The browser's EventSource retries by itself, but a run screen must never spin forever:
 *  - on a stream error the stream is closed and the run's status is read (`runStatus`);
 *  - a finished run replays the events after the last one seen, so the screen ends normally;
 *  - a running run is followed again from the last event seen (`?after=`), after a backoff;
 *  - a run the server no longer knows (404, e.g. after a restart) is reported as `lost`;
 *  - after `maxTries` failed attempts the state is `unreachable`, with `check()` for the
 *    person to try again. Nothing is ever re-sent: reattaching only reads.
 */
import type { RunEvent, RunStatus } from '../api/generated';
import { ApiError } from '../api/http';
import type { RunSubscription } from '../api/edit';

export type WatchState = 'live' | 'reconnecting' | 'unreachable' | 'lost' | 'finished';

/** Anything shaped like a run event: a generation run's, or a job search's (WP7a). */
export interface WatchedEvent { type: string; seq: number }
export interface WatchedStatus { state: string; events?: WatchedEvent[] }

export interface RunWatchApi<E extends WatchedEvent = RunEvent, S extends WatchedStatus = RunStatus> {
  subscribeRun(
    profileId: string,
    runId: string,
    onEvent: (event: E) => void,
    options?: { after?: number; onError?: (error: Event) => void },
  ): RunSubscription;
  runStatus(profileId: string, runId: string): Promise<S>;
}

export interface RunWatch {
  /** Try to reach the run again now ("Check status"). */
  check(): Promise<void>;
  close(): void;
  readonly lastSeq: number;
}

const TERMINAL = new Set(['done', 'failed', 'cancelled']);

export function watchRun<E extends WatchedEvent = RunEvent, S extends WatchedStatus = RunStatus>(
  api: RunWatchApi<E, S>,
  profileId: string,
  runId: string,
  handlers: { onEvent: (event: E) => void; onState: (state: WatchState) => void },
  options: { maxTries?: number; delays?: number[]; setTimer?: (fn: () => void, ms: number) => unknown; clearTimer?: (t: unknown) => void } = {},
): RunWatch {
  const delays = options.delays ?? [1000, 2000, 4000, 8000, 15000];
  const maxTries = options.maxTries ?? delays.length;
  const setTimer = options.setTimer ?? ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = options.clearTimer ?? ((t) => clearTimeout(t as ReturnType<typeof setTimeout>));
  let lastSeq = 0;
  let tries = 0;
  let closed = false;
  let ended = false;
  let subscription: RunSubscription | null = null;
  let timer: unknown = null;

  const deliver = (event: E): void => {
    if (closed || ended || event.seq <= lastSeq) return;
    lastSeq = event.seq;
    if (tries) { tries = 0; handlers.onState('live'); }
    handlers.onEvent(event);
    if (TERMINAL.has(event.type)) finish();
  };

  function finish(): void {
    ended = true;
    subscription?.close();
    subscription = null;
    handlers.onState('finished');
  }

  function subscribe(): void {
    subscription?.close();
    subscription = api.subscribeRun(profileId, runId, deliver, { after: lastSeq, onError: () => void dropped() });
  }

  async function dropped(): Promise<void> {
    if (closed || ended) return;
    subscription?.close();
    subscription = null;
    if (tries >= maxTries) { handlers.onState('unreachable'); return; }
    handlers.onState('reconnecting');
    const wait = delays[Math.min(tries, delays.length - 1)];
    tries += 1;
    timer = setTimer(() => { timer = null; void reach(); }, wait);
  }

  /** Read the run's status, replay what was missed, and follow it again if it still runs. */
  async function reach(): Promise<void> {
    if (closed || ended) return;
    let status: S;
    try {
      status = await api.runStatus(profileId, runId);
    } catch (error) {
      if (closed || ended) return;
      if (error instanceof ApiError && error.status === 404) { ended = true; handlers.onState('lost'); return; }
      await dropped();
      return;
    }
    if (closed || ended) return;
    for (const event of (status.events ?? []) as E[]) deliver(event);
    if (ended) return;
    if (status.state === 'finished') {
      // Finished, but its terminal event was not in the buffer: the outcome still settles it.
      finish();
      return;
    }
    tries = 0;
    handlers.onState('live');
    subscribe();
  }

  subscribe();
  return {
    get lastSeq() { return lastSeq; },
    async check() {
      if (closed || ended) return;
      if (timer !== null) { clearTimer(timer); timer = null; }
      tries = 0;
      handlers.onState('reconnecting');
      await reach();
    },
    close() {
      closed = true;
      if (timer !== null) clearTimer(timer);
      subscription?.close();
    },
  };
}
