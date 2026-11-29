/**
 * Wording for every character counter (ACCEPTANCE.md: one shared counter component).
 * The limit always comes from the API with the text it limits; this module only words it.
 */

export interface CounterState {
  count: number;
  limit: number;
  over: number;
  empty: boolean;
  valid: boolean;
}

export function counterState(text: string, limit: number): CounterState {
  const count = [...text].length;
  const over = Math.max(0, count - limit);
  const empty = text.trim() === '';
  return { count, limit, over, empty, valid: !empty && over === 0 };
}

const grouped = (n: number) => n.toLocaleString('en-GB');

/** Visible short form, for example "312 / 320" or "332 / 320, over by 12". */
export function counterLabel(state: CounterState): string {
  const base = `${grouped(state.count)} / ${grouped(state.limit)}`;
  return state.over ? `${base}, over by ${grouped(state.over)}` : base;
}

/** The message shown under a field that cannot be saved, or null when it can. */
export function counterProblem(state: CounterState): string | null {
  if (state.empty) return 'The wording is empty. Write the statement as it should appear.';
  if (state.over) {
    const unit = state.over === 1 ? 'character' : 'characters';
    return `Over by ${grouped(state.over)} ${unit}. Shorten to ${grouped(state.limit)}.`;
  }
  return null;
}
