import scenarios from './fixtures/scenarios.json';
import status from './fixtures/status.json';
import type { ApiClient, ProfileSummary, StatusLine } from './types';

type ScenarioName = keyof typeof scenarios;

export interface MockOptions {
  /** Fixture scenario; the dev/test URL parameter ?mock=<name> selects it. */
  scenario?: string;
  /** Artificial latency in ms, to exercise loading states. */
  delayMs?: number;
  /** Make rememberProfile reject, to exercise the write-failure warning. */
  failRemember?: boolean;
}

const MEMORY_KEY = 'cvtailor.mock.remembered-profile';

function readMemory(): string | null {
  try {
    return localStorage.getItem(MEMORY_KEY);
  } catch {
    return null;
  }
}

/** A stand-in for /api/v2 that serves fixture JSON. WP3 replaces this with a fetch-based client. */
export function createMockApi(options: MockOptions = {}): ApiClient {
  const name = (options.scenario && options.scenario in scenarios ? options.scenario : 'default') as ScenarioName;
  const scenario = scenarios[name] as { profiles: ProfileSummary[]; remembered: string | null };
  const wait = () => new Promise<void>((resolve) => setTimeout(resolve, options.delayMs ?? 0));

  return {
    async listProfiles() {
      await wait();
      return scenario.profiles.map((p) => ({ ...p }));
    },
    async getRememberedProfile() {
      await wait();
      // Browser storage stands in for <store>/preferences/gui.json (ADR 0022).
      return readMemory() ?? scenario.remembered;
    },
    async rememberProfile(profileId: string) {
      await wait();
      if (options.failRemember) throw new Error('The preference file could not be written.');
      try {
        localStorage.setItem(MEMORY_KEY, profileId);
      } catch {
        throw new Error('The preference could not be saved.');
      }
    },
    async getStatus() {
      await wait();
      return { ...(status as StatusLine) };
    },
  };
}
