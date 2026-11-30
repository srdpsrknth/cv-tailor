/** True on Apple platforms, where the palette key is ⌘K rather than Ctrl K. */
export function isMac(nav: { platform?: string; userAgent?: string } = globalThis.navigator ?? {}): boolean {
  return /Mac|iPhone|iPad/i.test(nav.platform ?? nav.userAgent ?? '');
}

export function paletteKeyLabel(mac: boolean = isMac()): string {
  return mac ? '⌘K' : 'Ctrl K';
}
