import type { ApplicationSummary, Desk } from '../api/generated';

export type NeedKind = 'suggestions' | 'stale' | 'answers';

export interface Need {
  id: string;
  kind: NeedKind;
  job_id: string;
  company: string;
  created_at: string;
  title: string;
  detail: string;
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const who = (company: string | undefined, role: string | undefined, fallback: string) =>
  [company, role].filter(Boolean).join(', ') || fallback;

/** One "needs you" list across the three kinds, oldest application first (the server's order within a kind is kept). */
export function buildNeeds(desk: Desk): Need[] {
  const needs: Need[] = [
    ...desk.suggestions.map((s): Need => ({
      id: `suggestions:${s.job_id}`, kind: 'suggestions', job_id: s.job_id, company: s.company ?? s.job_id, created_at: s.created_at,
      title: `Review ${plural(s.pending, 'suggested addition', 'suggested additions')}`,
      detail: `${who(s.company, s.title, s.job_id)}. ${s.pending} of ${s.total} still to review.`,
    })),
    ...desk.stale.map((s): Need => ({
      id: `stale:${s.job_id}`, kind: 'stale', job_id: s.job_id, company: s.company ?? s.job_id, created_at: s.created_at,
      title: 'Draft is out of date',
      detail: `${who(s.company, s.title, s.job_id)}. ${s.reason}`,
    })),
    ...desk.answers.map((s): Need => ({
      id: `answers:${s.job_id}`, kind: 'answers', job_id: s.job_id, company: s.company ?? s.job_id, created_at: s.created_at,
      title: `Answer ${plural(s.unanswered, 'portal question', 'portal questions')}`,
      detail: `${who(s.company, s.title, s.job_id)}. ${s.unanswered} of ${s.total} unanswered.`,
    })),
  ];
  return needs.sort((a, b) => a.created_at.localeCompare(b.created_at));
}

/** The newest applications first. */
export function recentApplications(apps: ApplicationSummary[], limit: number): ApplicationSummary[] {
  return [...apps].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, limit);
}
