/**
 * WP12 parity rows (docs/design/redesign/PARITY.md) that the e2e suites did not already cover:
 *  - test_the_country_selector_exists_and_warns_about_headquarters
 *  - test_review_without_suggestions_shows_no_claims_panel
 *  - test_review_renders_legacy_explanation_state_without_paid_call
 *  - test_workspace_reports_an_unavailable_application
 */
import { render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../src/api/http';
import { createMockApi } from '../../src/api/mock';
import type { ApplicationDetail } from '../../src/api/generated';
import ReadFields from '../../src/components/newapp/ReadFields.svelte';
import ReviewPanel from '../../src/components/workspace/ReviewPanel.svelte';
import SuggestionsList from '../../src/components/workspace/SuggestionsList.svelte';
import { NewAppStore } from '../../src/lib/newapp.svelte';
import { WorkspaceStore } from '../../src/lib/workspace.svelte';
import workspace from '../../src/api/fixtures/workspace.json';

const JOB = workspace.detail.job_id;

describe('parity with the Streamlit tests', () => {
  it('the country field says it is where you would work, not where the company is based', () => {
    const store = new NewAppStore(createMockApi(), 'analyst_a', 900, { parse: 0, estimate: 0, rule: 0 });
    render(ReadFields, { store });
    expect(screen.getByLabelText('Country of employment')).toBeInTheDocument();
    expect(screen.getByText(/Where you would work, not where the company is based/)).toBeInTheDocument();
  });

  it('a draft without suggestions says so and lists none', async () => {
    const api = createMockApi();
    api.getClaims = async () => [];
    const job = JOB;
    const store = new WorkspaceStore(api, 'analyst_a', job);
    await store.load();
    expect(store.detail).not.toBeNull();
    render(SuggestionsList, { store, pageLimit: 2 });
    expect(screen.getByText(/This draft has no suggested additions/)).toBeInTheDocument();
    expect(document.querySelectorAll('article.claim')).toHaveLength(0);
  });

  it('a legacy tailoring explanation is shown as saved, with nothing to call', async () => {
    const api = createMockApi();
    const draft = vi.spyOn(api, 'draftClaim');
    const job = JOB;
    const detail = { ...(await api.getApplication('analyst_a', job)), changes: [], explanation: { summary: 'Older drafts stored one explanation.' } } as ApplicationDetail;
    render(ReviewPanel, { which: 'tailoring', detail, fit: null });
    expect(screen.getByText('No differences were recorded for this draft.')).toBeInTheDocument();
    expect(screen.getByText('Older drafts stored one explanation.')).toBeInTheDocument();
    expect(draft).not.toHaveBeenCalled();
  });

  it('an application that cannot be read leaves an error to show, and nothing loaded', async () => {
    const api = createMockApi();
    api.getApplication = async () => { throw new ApiError(404, 'unknown_application', 'Application x was not found for this profile.'); };
    const store = new WorkspaceStore(api, 'analyst_a', 'x');
    await store.load();
    expect(store.detail).toBeNull();
    expect(store.loadError).toMatch(/was not found/);
  });
});
