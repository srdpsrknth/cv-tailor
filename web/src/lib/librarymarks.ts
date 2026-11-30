/** Which shape and tone mark each health and status value. The words are always shown beside the shape. */
export type MarkSpec = { shape: 'circle' | 'triangle' | 'square' | 'ring' | 'dash'; tone: 'ok' | 'warn' | 'bad' | 'ink' | 'signal' | 'muted' };

export function healthMark(health: string | null): MarkSpec {
  switch (health) {
    case 'current': return { shape: 'circle', tone: 'ok' };
    case 'stale': return { shape: 'triangle', tone: 'warn' };
    case 'check_failed': return { shape: 'square', tone: 'bad' };
    case 'not_checked': return { shape: 'ring', tone: 'muted' };
    default: return { shape: 'dash', tone: 'muted' };
  }
}

/** Today's computed statuses (ADR 0031: tracking is deferred). A user-set status will sit beside these. */
export function statusMark(status: string): MarkSpec {
  switch (status) {
    case 'Generated': return { shape: 'circle', tone: 'signal' };
    case 'Failed': return { shape: 'square', tone: 'bad' };
    case 'Answers only': return { shape: 'ring', tone: 'ink' };
    case 'CV only': return { shape: 'triangle', tone: 'warn' };
    default: return { shape: 'dash', tone: 'muted' };
  }
}
