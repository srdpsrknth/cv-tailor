import type { ApiClient, ProfileSummary } from '../api/types';
import { resolveInitialSelection } from './candidate';

export interface Banner {
  kind: 'switched' | 'warning';
  text: string;
  /** Present on a switch banner so the user can go straight back. */
  switchBackTo?: string;
}

/**
 * The active candidate and the rules for changing it (ADR 0022).
 * `epoch` increases on every switch; screens are keyed on it, so all draft, search
 * and review state of the previous candidate is discarded.
 */
export class CandidateStore {
  profiles = $state<ProfileSummary[]>([]);
  selectedId = $state<string | null>(null);
  loading = $state(true);
  loadError = $state<string | null>(null);
  epoch = $state(0);
  banner = $state<Banner | null>(null);
  /** Set while the user is asked whether to discard unsaved edits before a switch. */
  pendingSwitch = $state<{ to: string | null } | null>(null);

  private dirtyChecks = new Set<() => boolean>();

  constructor(private api: ApiClient) {}

  selected = $derived(this.profiles.find((p) => p.id === this.selectedId) ?? null);
  usable = $derived(this.profiles.filter((p) => p.usable));

  /** Screens with unsaved edits register here; a switch then asks first. Returns an unregister function. */
  registerDirtyCheck(check: () => boolean): () => void {
    this.dirtyChecks.add(check);
    return () => this.dirtyChecks.delete(check);
  }

  async init(): Promise<void> {
    this.loading = true;
    this.loadError = null;
    try {
      const [profiles, remembered] = await Promise.all([this.api.listProfiles(), this.api.getRememberedProfile()]);
      this.profiles = profiles;
      const resolution = resolveInitialSelection(profiles, remembered);
      this.selectedId = resolution.id; // null means "choose"; nothing is auto-selected.
    } catch (error) {
      this.loadError = error instanceof Error ? error.message : 'The profile list could not be loaded.';
    } finally {
      this.loading = false;
    }
  }

  /** Ask to switch to `id`, or to clear the selection with `null`. Asks first when edits are unsaved. */
  requestSwitch(id: string | null): void {
    if (id === this.selectedId) return;
    if (id !== null && !this.usable.some((p) => p.id === id)) return;
    if ([...this.dirtyChecks].some((check) => check())) {
      this.pendingSwitch = { to: id };
      return;
    }
    void this.commitSwitch(id);
  }

  confirmPendingSwitch(): void {
    const pending = this.pendingSwitch;
    this.pendingSwitch = null;
    if (pending) void this.commitSwitch(pending.to);
  }

  cancelPendingSwitch(): void {
    this.pendingSwitch = null;
  }

  dismissBanner(): void {
    this.banner = null;
  }

  private async commitSwitch(id: string | null): Promise<void> {
    const previous = this.selected;
    this.selectedId = id;
    this.epoch += 1;
    const next = this.profiles.find((p) => p.id === id) ?? null;
    if (next && previous) {
      this.banner = {
        kind: 'switched',
        text: `Switched to ${next.name}. Drafts, search and review state for ${previous.name} were cleared.`,
        switchBackTo: previous.id,
      };
    } else {
      this.banner = null;
    }
    // Clearing does not touch the remembered id; it is not re-selected within this session.
    if (id === null) return;
    try {
      await this.api.rememberProfile(id);
    } catch (error) {
      const why = error instanceof Error ? ` ${error.message}` : '';
      this.banner = {
        kind: 'warning',
        text: `${next?.name ?? 'The candidate'} is selected, but the choice could not be remembered for next time.${why}`,
      };
    }
  }
}
