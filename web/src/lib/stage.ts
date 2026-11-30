import type { ApplicationStage } from '../api/generated';
import type { MarkSpec } from './librarymarks';

/** The candidate's own note on an application. Never changes the documents. */
export type Stage = ApplicationStage['stage'];

export const STAGES: Stage[] = ['in_progress', 'sent', 'not_sending'];

export const STAGE_LABEL: Record<Stage, string> = {
  in_progress: 'In progress',
  sent: 'Sent',
  not_sending: 'Not sending',
};

/** The bulk and row button wording, verb first. */
export const STAGE_ACTION: Record<Stage, string> = {
  in_progress: 'Mark as in progress',
  sent: 'Mark as sent',
  not_sending: 'Mark as not sending',
};

/** An application with no saved stage is in progress. */
export function stageOf(app: { stage?: Stage | null }): Stage {
  return app.stage ?? 'in_progress';
}

/** Shape and the stage's words always appear together. */
export function stageMark(stage: Stage): MarkSpec {
  switch (stage) {
    case 'sent': return { shape: 'circle', tone: 'ok' };
    case 'not_sending': return { shape: 'dash', tone: 'muted' };
    default: return { shape: 'ring', tone: 'ink' };
  }
}

export interface StagePlan {
  /** The applications whose stage would really change. */
  targets: string[];
  /** Each target's stage before the change, so it can be undone. */
  previous: Record<string, Stage>;
}

export function planStageChange(apps: { job_id: string; stage?: Stage | null }[], ids: string[], stage: Stage): StagePlan {
  const wanted = new Set(ids);
  const plan: StagePlan = { targets: [], previous: {} };
  for (const app of apps) {
    if (!wanted.has(app.job_id) || stageOf(app) === stage) continue;
    plan.targets.push(app.job_id);
    plan.previous[app.job_id] = stageOf(app);
  }
  return plan;
}

/** "Marked Halden Grid as sent." or "Marked 3 applications as not sending." */
export function stageNotice(count: number, stage: Stage, firstName: string): string {
  const what = count === 1 ? firstName : `${count} applications`;
  return `Marked ${what} as ${STAGE_LABEL[stage].toLowerCase()}.`;
}
