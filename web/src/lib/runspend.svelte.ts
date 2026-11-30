/**
 * What the status line shows for a generation run, shared between the New application
 * screen (which knows the live spend) and the shell (which draws the status line).
 * `version` goes up whenever a run ends, so the shell re-reads the month's spend.
 */
class RunSpend {
  /** The live or last-finished run's spend in USD, or null when there is nothing to show. */
  usd = $state<number | null>(null);
  version = $state(0);

  set(usd: number | null): void {
    this.usd = usd;
  }

  clear(): void {
    this.usd = null;
  }

  /** A run ended: ask the shell to read the month's spend again. */
  refreshMonth(): void {
    this.version += 1;
  }
}

export const runSpend = new RunSpend();
