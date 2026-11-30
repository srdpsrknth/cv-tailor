export interface Command {
  id: string;
  label: string;
  /** Extra words that should match, such as "dark mode" for a theme command. */
  keywords?: string;
  /** Shown at the right, for example a shortcut. */
  hint?: string;
  run: () => void;
}

/** Every word typed must appear in the label or keywords. Label prefix matches rank first. */
export function filterCommands(commands: Command[], query: string): Command[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return commands;
  const scored: { command: Command; score: number; index: number }[] = [];
  commands.forEach((command, index) => {
    const label = command.label.toLowerCase();
    const haystack = `${label} ${(command.keywords ?? '').toLowerCase()}`;
    if (!words.every((w) => haystack.includes(w))) return;
    let score = 2;
    if (label.startsWith(words[0])) score = 0;
    else if (label.split(/\s+/).some((part) => part.startsWith(words[0]))) score = 1;
    scored.push({ command, score, index });
  });
  scored.sort((a, b) => a.score - b.score || a.index - b.index);
  return scored.map((s) => s.command);
}

export function resultsAnnouncement(count: number, query: string): string {
  if (count === 0) return query.trim() ? 'No actions match.' : 'No actions available.';
  return count === 1 ? '1 action available.' : `${count} actions available.`;
}
