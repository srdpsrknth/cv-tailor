export type ThemeMode = 'system' | 'light' | 'dark';

const KEY = 'cvtailor.theme';
const ORDER: ThemeMode[] = ['system', 'light', 'dark'];

function load(): ThemeMode {
  try {
    const value = localStorage.getItem(KEY);
    if (value === 'light' || value === 'dark' || value === 'system') return value;
  } catch {
    /* storage unavailable: fall back to the system setting */
  }
  return 'system';
}

/** System, light or dark. "System" removes the attribute so tokens.css follows prefers-color-scheme. */
export class Theme {
  mode = $state<ThemeMode>(load());

  constructor() {
    this.apply();
  }

  label = $derived(this.mode[0].toUpperCase() + this.mode.slice(1));

  set(mode: ThemeMode): void {
    this.mode = mode;
    this.apply();
    try {
      localStorage.setItem(KEY, mode);
    } catch {
      /* not persisted; still applied for this session */
    }
  }

  cycle(): void {
    this.set(ORDER[(ORDER.indexOf(this.mode) + 1) % ORDER.length]);
  }

  private apply(): void {
    const root = document.documentElement;
    if (this.mode === 'system') root.removeAttribute('data-theme');
    else root.setAttribute('data-theme', this.mode);
  }
}
