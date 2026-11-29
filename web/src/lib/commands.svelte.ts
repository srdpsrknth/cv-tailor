/**
 * Commands a screen adds to the command palette while it is on screen (WP12, ACCEPTANCE.md
 * "Shortcuts"): the workspace's suggestion actions, Settings' "Verify key". The shell's own
 * commands (Go to, candidates, theme) are listed by App; these are appended after them.
 */
import type { Command } from './palette';

class ScreenCommands {
  private sources = $state<{ id: number; get: () => Command[] }[]>([]);
  private next = 0;

  /** Every command from every mounted screen, read fresh each time the palette lists them. */
  get all(): Command[] {
    return this.sources.flatMap((source) => source.get());
  }

  /** Add a screen's commands; call the returned function when the screen goes away. */
  provide(get: () => Command[]): () => void {
    const id = ++this.next;
    this.sources = [...this.sources, { id, get }];
    return () => {
      this.sources = this.sources.filter((source) => source.id !== id);
    };
  }
}

export const screenCommands = new ScreenCommands();
