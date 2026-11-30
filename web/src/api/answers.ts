import type { AnswersDraft, AnswersEstimate, AnswersSaved, PublicSource, SplitQuestionsResponse } from './generated';

/** The portal-answers calls (WP9). The core read is `WorkspaceApi.getAnswers`. */
export interface AnswersApi {
  /** Free: what drafting these questions would send and roughly cost. Never calls a provider. */
  estimateAnswers(profileId: string, jobId: string, body: AnswersBody): Promise<AnswersEstimate>;
  /** **Paid.** `confirm_paid` is always true here: the screen calls this only from the confirm group. */
  draftAnswers(profileId: string, jobId: string, body: AnswersBody): Promise<AnswersDraft>;
  /** A stale `expected_revision`, or a damaged history, rejects with a 409 `answer_conflict`. */
  saveAnswers(profileId: string, jobId: string, body: SaveBody): Promise<AnswersSaved>;
  splitQuestions(text: string): Promise<SplitQuestionsResponse>;
  validateSource(source: PublicSource): Promise<PublicSource>;
}

export interface AnswersBody {
  questions: Record<string, unknown>[];
  public_sources: PublicSource[];
}

export interface SaveBody extends AnswersBody {
  expected_revision: string | null;
  answers: Record<string, string>;
}

type Request = <T>(method: string, path: string, body?: unknown) => Promise<T>;

const enc = encodeURIComponent;

export function answersHttp(request: Request): AnswersApi {
  const app = (profileId: string, jobId: string) => `/profiles/${enc(profileId)}/applications/${enc(jobId)}/answers`;
  return {
    estimateAnswers: (p, j, body) => request('POST', `${app(p, j)}/estimate`, body),
    draftAnswers: (p, j, body) => request('POST', `${app(p, j)}/draft`, { ...body, confirm_paid: true }),
    saveAnswers: (p, j, body) => request('PUT', app(p, j), body),
    splitQuestions: (text) => request('POST', '/answers/split-questions', { text }),
    validateSource: (source) => request('POST', '/answers/public-source', source),
  };
}
