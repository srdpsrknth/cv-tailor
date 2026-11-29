import type { AnswerQuestion, AnswerSheet, AnswersDraft, PublicSource } from './generated';
import type { AnswersApi } from './answers';
import { ApiError } from './http';

/**
 * An in-memory answers store that behaves like /api/v2: revisions, 409 on a stale
 * revision, blocking warnings, drafts with evidence. Scenarios (`?mock=<name>`):
 * `answers-diverged`, `answers-sync-conflict`, `answers-incomplete` load with the
 * server's warnings; `answers-seeded` loads two saved questions.
 */
export function createAnswersMock(scenario: string | undefined, wait: () => Promise<void>): AnswersApi & { getAnswers(): Promise<AnswerSheet> } {
  const warnings: Record<string, string> = {
    'answers-diverged': 'Answer edits diverged. Both histories are preserved. Resolve the competing revisions before saving.',
    'answers-sync-conflict': 'A sync conflict copy exists in answer history. Recover the competing edits before saving.',
    'answers-incomplete': 'Answer history is incomplete or still syncing. Wait for the missing revisions before saving.',
  };
  let questions: AnswerQuestion[] =
    scenario === 'answers-seeded'
      ? [
          { id: 'seed1', text: 'Why do you want to work at Nordwind?', max_characters: 400, answer: 'The dbt move is the work I know.' },
          { id: 'seed2', text: 'What are your salary expectations?', manual_only: true, answer: '' },
        ]
      : [];
  let sources: PublicSource[] = [];
  let revision: string | null = scenario === 'answers-seeded' ? 'r1' : null;
  let counter = 1;

  return {
    async getAnswers() {
      await wait();
      return {
        questions: JSON.parse(JSON.stringify(questions)) as AnswerQuestion[],
        public_sources: sources.map((s) => ({ ...s })),
        revision,
        warnings: scenario && warnings[scenario] ? [warnings[scenario]] : [],
        max_questions: 12,
        max_public_sources: 8,
      };
    },
    async estimateAnswers(_p, _j, body) {
      await wait();
      const manual = body.questions.filter((q) => q.manual_only === true).length;
      const toDraft = body.questions.length - manual;
      return {
        questions: body.questions.length, to_draft: toDraft, manual, input_tokens: 900 * toDraft,
        output_tokens: 250 * toDraft, cost_usd: toDraft ? 0.0042 * toDraft : null, priced: true,
        model: 'synthetic-model-a', cost_cap_usd: 1, problems: [],
      };
    },
    async draftAnswers(_p, _j, body) {
      await wait();
      const drafts = body.questions.map((q) => {
        const id = String(q.id);
        if (q.manual_only === true) return { question_id: id, status: 'manual', text: '', evidence_ids: [], missing_facts: [], characters: 0, words: 0, message: 'Enter or confirm this value yourself.' };
        if (String(q.text).toLowerCase().includes('relocat'))
          return { question_id: id, status: 'needs_facts', text: '', evidence_ids: [], missing_facts: ['Where you would relocate from'], characters: 0, words: 0, message: '' };
        const text = 'My last two years were spent moving hand-written SQL jobs into a tested dbt project.';
        return { question_id: id, status: 'drafted', text, evidence_ids: ['profile-1', 'posting'], missing_facts: [], characters: text.length, words: text.split(' ').length, limits_met: true, message: '' };
      });
      const result: AnswersDraft = {
        drafts,
        evidence: [
          { id: 'profile-1', source: 'saved_profile', text: 'Documented reusable SQL models across the landing and aggregated layers.' },
          { id: 'posting', source: 'posting', text: 'Our modelling layer is moving from hand-written SQL jobs to a tested dbt project.' },
        ],
        warnings: [],
        usage: { cost_usd: 0.0039, cost_source: 'estimated' },
      };
      return result;
    },
    async saveAnswers(_p, _j, body) {
      await wait();
      if (scenario && warnings[scenario]) throw new ApiError(409, 'answer_conflict', warnings[scenario]);
      if (body.expected_revision !== revision)
        throw new ApiError(409, 'answer_conflict', 'Saved answers changed since you opened them. Reload the latest revision before saving.');
      questions = body.questions.map((q) => ({ ...(q as unknown as AnswerQuestion), answer: body.answers[String(q.id)] ?? '' }));
      sources = body.public_sources.map((s) => ({ ...s }));
      revision = `r${++counter}`;
      return { revision, warnings: [] };
    },
    async splitQuestions(text) {
      await wait();
      const parts = text.split(/\r?\n[ \t]*\r?\n/).map((p) => p.trim()).filter(Boolean);
      return { questions: parts, new_ids: parts.map((_, i) => `n${Date.now().toString(36)}${i}`) };
    },
    async validateSource(source) {
      await wait();
      if (!/^https?:\/\/[^\s/]+/.test(source.url.trim())) throw new ApiError(400, 'invalid_request', 'Enter a public HTTP or HTTPS page URL without credentials.');
      return { url: source.url.trim(), snippet: source.snippet.trim() };
    },
  };
}
