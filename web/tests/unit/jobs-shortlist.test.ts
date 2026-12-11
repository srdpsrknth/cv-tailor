import { render, screen, waitFor, within } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../src/api/http';
import { createMockApi } from '../../src/api/mock';
import type { JobsApi } from '../../src/api/types';
import { dayLabel, dismissedHidden, freshnessNote, lastRunLabel, newSinceLabel } from '../../src/lib/jobs';
import Jobs from '../../src/screens/Jobs.svelte';

/**
 * WP5 (R17, R18, R30): Save, Mark applied and Dismiss with undo on result cards, the Shortlist
 * section with its status filter, "new" badges, expiry labels and each saved search's last run.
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

const results = () => screen.getByRole('list', { name: 'Search results' });
const shortlistSection = () => screen.getByTestId('shortlist');

describe('labels', () => {
  it('says what is new, what expired and when a saved search last ran', () => {
    expect(newSinceLabel(0)).toBeNull();
    expect(newSinceLabel(1)).toBe('1 new posting since your last run');
    expect(newSinceLabel(3)).toBe('3 new postings since your last run');
    expect(lastRunLabel(null)).toBe('Not run yet');
    expect(lastRunLabel({ last_run_at: '2026-12-03T09:00:00+00:00', new: 2 })).toBe('Last run 3 Dec 2026 · 2 new since your last run');
    expect(lastRunLabel({ last_run_at: '2026-12-03T09:00:00+00:00', new: 0 })).toBe('Last run 3 Dec 2026 · nothing new since your last run');
    expect(freshnessNote({ state: 'live', label: 'Still listed' })).toBeNull();
    expect(freshnessNote({ state: 'unknown', label: 'Not confirmed' })).toBeNull();
    expect(freshnessNote({ state: 'expired', label: 'No longer listed', expired_at: '2026-12-01T00:00:00Z' })).toBe('No longer listed since 1 Dec 2026');
    expect(freshnessNote({ state: 'missing', label: 'Missing from the last full read' })).toBe('Missing from the last full read');
    expect(dayLabel('nonsense')).toBeNull();
    expect(dismissedHidden({ exclusions: [{ reason: 'dismissed', label: '', count: 2 }] } as never)).toBe(2);
  });
});

describe('result cards', () => {
  it('marks new postings and says how many are new since the last run', async () => {
    const user = userEvent.setup();
    setup();
    await searchAndWait(user);
    expect(screen.getByTestId('new-since')).toHaveTextContent('2 new postings since your last run');
    expect(within(results()).getAllByText('New').length).toBeGreaterThan(0);
  });

  it('saves a posting, shows it on the shortlist, and unsaves it with a second press', async () => {
    const user = userEvent.setup();
    setup();
    await searchAndWait(user);
    const card = within(results()).getAllByRole('article')[0];
    await user.click(within(card).getByRole('button', { name: /^Save\s*:/ }));
    const pressed = await within(card).findByRole('button', { name: /^Saved\s*:/ }, LONG);
    expect(pressed).toHaveAttribute('aria-pressed', 'true');
    await waitFor(() => expect(within(shortlistSection()).getByRole('button', { name: /^Saved/ })).toHaveTextContent('Saved 2'));
    await user.click(pressed);
    expect(await within(card).findByRole('button', { name: /^Save\s*:/ }, LONG)).toHaveAttribute('aria-pressed', 'false');
  });

  it('collapses a dismissed card with Restore, moves focus there, and Restore undoes it', async () => {
    const user = userEvent.setup();
    setup();
    await searchAndWait(user);
    const card = within(results()).getAllByRole('article')[0];
    await user.click(within(card).getByRole('button', { name: /^Dismiss\s*:/ }));
    const restore = await within(card).findByRole('button', { name: /^Restore\s*:/ }, LONG);
    await waitFor(() => expect(restore).toHaveFocus());
    expect(within(card).getByText('Dismissed. Later searches hide it.')).toBeInTheDocument();
    await user.click(restore);
    const back = await within(card).findByRole('button', { name: /^Dismiss\s*:/ }, LONG);
    await waitFor(() => expect(back).toHaveFocus());
  });

  it('hides dismissed postings in the next search and offers to show them', async () => {
    const user = userEvent.setup();
    setup();
    await searchAndWait(user);
    await user.click(within(results()).getAllByRole('button', { name: /^Dismiss\s*:/ })[0]);
    await within(results()).findByRole('button', { name: /^Restore\s*:/ });
    await searchAndWait(user);
    const show = await screen.findByRole('button', { name: 'Show 1 dismissed' });
    expect(within(results()).queryByRole('button', { name: /^Restore\s*:/ })).toBeNull();
    await user.click(show);
    await screen.findByRole('button', { name: 'Hide dismissed postings' }, LONG);
    expect(await within(results()).findByRole('button', { name: /^Restore\s*:/ })).toBeInTheDocument();
  });

  it('says so beside the card when the shortlist cannot be changed', async () => {
    const user = userEvent.setup();
    setup(() => ({ changeShortlist: vi.fn().mockRejectedValue(new ApiError(409, 'state_unreadable', 'job_shortlist.json is not valid JSON.')) }));
    await searchAndWait(user);
    await user.click(within(results()).getAllByRole('button', { name: /^Save\s*:/ })[0]);
    expect(await within(results()).findByRole('alert')).toHaveTextContent('job_shortlist.json is not valid JSON.');
  });
});

describe('the Shortlist section', () => {
  it('lists entries with their freshness and filters by status', async () => {
    const user = userEvent.setup();
    setup();
    const section = await screen.findByTestId('shortlist', {}, LONG);
    expect(await within(section).findByText('Clinical Data Analyst')).toBeInTheDocument();
    expect(within(section).getByText(/No longer listed since 1 Dec 2026/)).toBeInTheDocument();
    await user.click(within(section).getByRole('button', { name: /^Dismissed/ }));
    expect(within(section).getByText('No dismissed postings.')).toBeInTheDocument();
    await user.click(within(section).getByRole('button', { name: /^All/ }));
    expect(within(section).getByText('Clinical Data Analyst')).toBeInTheDocument();
  });

  it('removes an entry with Undo, and Undo puts it back', async () => {
    const user = userEvent.setup();
    setup();
    const section = await screen.findByTestId('shortlist', {}, LONG);
    await user.click(await within(section).findByRole('button', { name: 'Remove: Clinical Data Analyst' }));
    const undo = await within(section).findByRole('button', { name: 'Undo' });
    await waitFor(() => expect(undo).toHaveFocus());
    expect(within(section).queryByText('Clinical Data Analyst', { selector: 'a' })).toBeNull();
    await user.click(undo);
    expect(await within(section).findByText('Clinical Data Analyst')).toBeInTheDocument();
  });

  it('changes a status and keeps focus on the section heading', async () => {
    const user = userEvent.setup();
    setup();
    const section = await screen.findByTestId('shortlist', {}, LONG);
    await user.click(await within(section).findByRole('button', { name: 'Mark applied: Clinical Data Analyst' }));
    await waitFor(() => expect(screen.getByRole('heading', { name: /^Shortlist/ })).toHaveFocus());
    expect(within(section).getByText(/^Applied on/)).toBeInTheDocument();
  });
});

describe('saved searches', () => {
  it('shows each saved search\'s last run and what was new', async () => {
    const user = userEvent.setup();
    setup();
    await user.click(await screen.findByRole('button', { name: 'Save this search' }, LONG));
    await user.type(screen.getByLabelText('Name for this search'), 'Weekly');
    await user.click(screen.getByRole('button', { name: 'Save search' }));
    expect(await screen.findByTestId('saved-last-run')).toHaveTextContent('Not run yet');
    await user.click(screen.getByRole('button', { name: /^Run\s*Weekly$/ }));
    await screen.findByRole('heading', { level: 2, name: 'Results' }, LONG);
    await waitFor(() => expect(screen.getByTestId('saved-last-run')).toHaveTextContent('Last run 10 Dec 2026 · 2 new since your last run'));
  });
});
