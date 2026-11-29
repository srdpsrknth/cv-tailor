import { beforeEach, describe, expect, it } from 'vitest';
import { isSingleKey, ShortcutSetting } from '../../src/lib/shortcuts.svelte';

describe('single-key shortcut setting (WCAG 2.1.4)', () => {
  beforeEach(() => localStorage.clear());

  it('is on by default', () => {
    expect(new ShortcutSetting().singleKeys).toBe(true);
  });

  it('turns off, and is remembered by the next page load', () => {
    const setting = new ShortcutSetting();
    setting.set(false);
    expect(setting.singleKeys).toBe(false);
    expect(new ShortcutSetting().singleKeys).toBe(false);
    setting.set(true);
    expect(new ShortcutSetting().singleKeys).toBe(true);
  });

  it('only a lone printable key counts as a single-key shortcut', () => {
    const k = (key: string, mods = {}) => ({ key, metaKey: false, ctrlKey: false, altKey: false, ...mods });
    expect(isSingleKey(k('j'))).toBe(true);
    expect(isSingleKey(k('?'))).toBe(true);
    expect(isSingleKey(k('Escape'))).toBe(false);
    expect(isSingleKey(k('k', { metaKey: true }))).toBe(false);
    expect(isSingleKey(k('a', { ctrlKey: true }))).toBe(false);
  });
});
