import { render, screen, waitFor, within } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../src/api/http';
import { createMockApi } from '../../src/api/mock';
import type { JobsApi } from '../../src/api/types';
import Jobs from '../../src/screens/Jobs.svelte';

/**
 * The Jobs screen's failure and waiting states (WP7a review): a failed board toggle, a failed page
 * move, the gap between the last event and the first page, reattach and focus. The mock API plays
 * a scripted search; each test breaks one call.
 */

beforeAll(() => {
  if (!window.matchMedia) {
    window.matchMedia = ((query: string) => ({
      matches: false, media: query, onchange: null,
      addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, dispatchEvent: () => false,
    })) as unknown as typeof window.matchMedia;
  }
});

afterEach(() => sessionStorage.clear());

const LONG = { timeout: 5000 };

function setup(override: (api: JobsApi) => Partial<JobsApi> = () => ({})) {
  const base = createMockApi() as unknown as JobsApi;
  const api = { ...base, ...override(base) } as JobsApi;
  render(Jobs, { api, profileId: 'analyst_a', candidateName: 'Alex Sample' });
  return api;
}

async function searchAndWait(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: 'Search jobs' }));
  await screen.findByRole('heading', { level: 2, name: 'Results' }, LONG);
}

describe('board toggle', () => {
  it('puts the box back and says so when the change fails', async () => {
    const user = userEvent.setup();
    setup(() => ({ setJobSourceEnabled: vi.fn().mockRejectedValue(new ApiError(500, 'internal_error', 'The disk is full.')) }));
    const boards = await screen.findByRole('list', { name: 'Configured boards' }, LONG);
    const box = within(boards).getAllByRole('checkbox')[0] as HTMLInputElement;
    expect(box.checked).toBe(true);
    await user.click(box);
    expect(await screen.findByText(/could not be switched off\. The disk is full\./)).toBeInTheDocument();
    expect(box.checked).toBe(true);
  });

  it('reloads the list and shows what is saved after a stale change', async () => {
    const user = userEvent.setup();
    const api = setup((b) => ({
      setJobSourceEnabled: vi.fn().mockRejectedValue(new ApiError(409, 'stale_sources', 'The list changed.')),
      listJobSources: vi.fn(b.listJobSources.bind(b)),
    }));
    const boards = await screen.findByRole('list', { name: 'Configured boards' }, LONG);
    const box = within(boards).getAllByRole('checkbox')[0] as HTMLInputElement;
    await user.click(box);
    expect(await screen.findByText(/changed in another window/)).toBeInTheDocument();
    expect(api.listJobSources).toHaveBeenCalledTimes(2);
    expect(box.checked).toBe(true);
  });
});

describe('paging', () => {
  it('keeps the current page and the cursor when the next page fails, then retries the move', async () => {
    const user = userEvent.setup();
    let fail = true;
    setup((b) => ({
      jobSearchResults: vi.fn(async (p: string, run: string, cursor?: string | null) => {
        if (cursor && fail) throw new ApiError(500, 'internal_error', 'The server is busy.');
        return b.jobSearchResults(p, run, cursor);
      }),
    }));
    await searchAndWait(user);
    const summary = () => document.querySelector('.jobs-summary')?.textContent ?? '';
    expect(summary()).toMatch(/^Results 1–10 of/);
    await user.click(screen.getByRole('button', { name: 'Next page' }));
    expect(await screen.findByTestId('page-error')).toHaveTextContent('The server is busy.');
    expect(summary()).toMatch(/^Results 1–10 of/);
    expect(screen.getAllByRole('article').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Previous page' })).toBeDisabled();

    fail = false;
    await user.click(within(screen.getByTestId('page-error')).getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(summary()).toMatch(/^Results 11–/));
    expect(screen.queryByTestId('page-error')).toBeNull();
    expect(screen.getByRole('button', { name: 'Previous page' })).toBeEnabled();
  });
});

describe('waiting for results', () => {
  it('says the results are loading between the last event and the first page', async () => {
    const user = userEvent.setup();
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => { release = resolve; });
    setup((b) => ({
      jobSearchResults: vi.fn(async (p: string, run: string, cursor?: string | null) => {
        await gate;
        return b.jobSearchResults(p, run, cursor);
      }),
    }));
    await user.click(await screen.findByRole('button', { name: 'Search jobs' }));
    const loading = await screen.findByText('Loading the results', {}, LONG);
    expect(loading).toHaveAttribute('role', 'status');
    expect(screen.queryByText(/Set the query and filters, then search/)).toBeNull();
    release();
    await screen.findByRole('heading', { level: 2, name: 'Results' }, LONG);
  });
});

describe('starting, cancelling and reattaching', () => {
  it('moves focus to the progress heading when a search starts and when Cancel is pressed', async () => {
    const user = userEvent.setup();
    setup();
    await user.click(await screen.findByRole('button', { name: 'Search jobs' }));
    const heading = await screen.findByRole('heading', { level: 2, name: 'Searching' });
    await waitFor(() => expect(heading).toHaveFocus());
    await user.click(screen.getByRole('button', { name: 'Cancel search' }));
    await waitFor(() => expect(document.activeElement).not.toBe(document.body));
  });

  it('marks a refused country on its field from the server problem path', async () => {
    const user = userEvent.setup();
    setup();
    const country = await screen.findByLabelText('Country');
    await user.clear(country);
    await user.type(country, 'Atlantis');
    await user.click(screen.getByRole('button', { name: 'Search jobs' }));
    const field = screen.getByLabelText('Country');
    await waitFor(() => expect(field).toHaveFocus());
    expect(document.getElementById('jobs-country-err')).toHaveTextContent('Unknown search country');
  });

  it('does not let a slow reattach replace a search the user started', async () => {
    const user = userEvent.setup();
    sessionStorage.setItem('cvtailor.jobs-run.analyst_a', 'old-run');
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => { release = resolve; });
    const api = setup((b) => ({
      jobSearchStatus: vi.fn(async (p: string, run: string) => {
        if (run === 'old-run') {
          await gate;
          return { run_id: 'old-run', profile_id: p, state: 'finished' as const, created_at: '', cancel_requested: false, last_seq: 0, events: [] };
        }
        return b.jobSearchStatus(p, run);
      }),
      subscribeJobSearch: vi.fn(b.subscribeJobSearch.bind(b)),
    }));
    await user.click(await screen.findByRole('button', { name: 'Search jobs' }));
    await screen.findByRole('heading', { level: 2, name: 'Searching' });
    release();
    await screen.findByRole('heading', { level: 2, name: 'Results' }, LONG);
    const followed = (api.subscribeJobSearch as ReturnType<typeof vi.fn>).mock.calls.map((call) => call[1]);
    expect(followed).not.toContain('old-run');
    expect(sessionStorage.getItem('cvtailor.jobs-run.analyst_a')).not.toBe('old-run');
  });
});
