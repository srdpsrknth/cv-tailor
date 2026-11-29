/**
 * "Turn off single-key shortcuts" (WCAG 2.1.4), applied app-wide.
 *
 * Single printable-key shortcuts (the workspace's J, K, A, E, D, U and the shell's `?`) check
 * `shortcuts.singleKeys` before acting. Ctrl/Cmd combinations, Escape and the command palette are
 * not single-key shortcuts and are never affected. The choice is kept in this browser only.
 */
const KEY = 'cvtailor.singleKeyShortcuts';

function load(): boolean {
  try {
    return localStorage.getItem(KEY) !== 'off';
  } catch {
    return true; // storage unavailable: keep the default
  }
}

export class ShortcutSetting {
  /** True when single-key shortcuts are on (the default). */
  singleKeys = $state(load());

  set(on: boolean): void {
    this.singleKeys = on;
    try {
      localStorage.setItem(KEY, on ? 'on' : 'off');
    } catch {
      /* not persisted; still applied for this session */
    }
  }
}

/** The one app-wide setting. */
export const shortcuts = new ShortcutSetting();

/** Whether a key press may act as a single-key shortcut: it must be a lone printable key with no modifier. */
export function isSingleKey(event: Pick<KeyboardEvent, 'key' | 'metaKey' | 'ctrlKey' | 'altKey'>): boolean {
  return event.key.length === 1 && !event.metaKey && !event.ctrlKey && !event.altKey;
}
