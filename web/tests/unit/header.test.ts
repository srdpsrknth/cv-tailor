import { render, screen } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ApiClient } from '../../src/api/types';
import Header from '../../src/components/Header.svelte';
import { CandidateStore } from '../../src/lib/candidate.svelte';
import { ROUTES } from '../../src/lib/routes';
import { Theme } from '../../src/lib/theme.svelte';

const api: ApiClient = {
  listProfiles: async () => [{ id: 'mira-okafor', name: 'Mira Okafor', usable: true }],
  getRememberedProfile: async () => 'mira-okafor',
  rememberProfile: async () => {},
  getStatus: async () => ({ cv_pages: null, lines_spare: null, letter_words: null, run_cost_usd: null, month_label: 'November', month_spend_usd: 0 }),
};

/** jsdom has no layout, so give the nav a measured width. */
function navWidths(scroll: number, client: number): void {
  vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockImplementation(function (this: Element) {
    return this.matches('nav.main') ? scroll : 0;
  });
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(function (this: Element) {
    return this.matches('nav.main') ? client : 0;
  });
}

async function renderHeader() {
  const candidates = new CandidateStore(api);
  await candidates.init();
  return render(Header, { current: 'desk', candidates, theme: new Theme(), onOpenPalette: () => {} });
}

afterEach(() => vi.restoreAllMocks());

describe('Header stacking', () => {
  it('stays on one row when the nav fits', async () => {
    navWidths(480, 600);
    await renderHeader();
    expect(screen.getByRole('banner')).not.toHaveClass('stacked');
  });

  it('moves the nav to its own row when it does not fit, and still shows every link', async () => {
    navWidths(640, 420);
    await renderHeader();
    expect(screen.getByRole('banner')).toHaveClass('stacked');
    const nav = screen.getByRole('navigation', { name: 'Main' });
    const links = nav.querySelectorAll('a');
    expect(links).toHaveLength(ROUTES.length);
    links.forEach((link) => expect(link).not.toHaveAttribute('hidden'));
  });

  it('marks the current screen and gives "New" its full accessible name', async () => {
    navWidths(100, 600);
    await renderHeader();
    expect(screen.getByRole('link', { name: 'Desk' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'New application' })).toHaveTextContent('New application');
  });

  it('shows the candidate name and id', async () => {
    navWidths(100, 600);
    await renderHeader();
    expect(screen.getByText('Mira Okafor')).toBeVisible();
    expect(screen.getByText('mira-okafor')).toBeVisible();
  });

  it('names the palette and theme buttons by their visible labels', async () => {
    navWidths(100, 600);
    await renderHeader();
    expect(screen.getByRole('button', { name: /^Command palette, / })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Theme: System' })).toHaveTextContent('System');
  });
});
