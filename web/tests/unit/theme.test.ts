import { describe, expect, it } from 'vitest';
import { Theme } from '../../src/lib/theme.svelte';

describe('Theme', () => {
  it('cycles system, light, dark and sets data-theme only for light and dark', () => {
    const theme = new Theme();
    const root = document.documentElement;
    expect(theme.mode).toBe('system');
    expect(root).not.toHaveAttribute('data-theme');
    theme.cycle();
    expect(root).toHaveAttribute('data-theme', 'light');
    theme.cycle();
    expect(root).toHaveAttribute('data-theme', 'dark');
    theme.cycle();
    expect(root).not.toHaveAttribute('data-theme');
  });

  it('remembers the choice', () => {
    new Theme().set('dark');
    expect(new Theme().mode).toBe('dark');
  });
});
