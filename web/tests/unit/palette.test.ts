import { render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import CommandPalette from '../../src/components/CommandPalette.svelte';
import { filterCommands, type Command } from '../../src/lib/palette';

const make = (): Command[] => [
  { id: 'go-library', label: 'Go to Library', run: vi.fn() },
  { id: 'go-settings', label: 'Go to Settings', keywords: 'preferences', run: vi.fn() },
  { id: 'theme-dark', label: 'Theme: dark', keywords: 'appearance night', run: vi.fn() },
];

describe('filterCommands', () => {
  it('returns everything for an empty query', () => {
    expect(filterCommands(make(), '  ')).toHaveLength(3);
  });

  it('requires every word and matches keywords', () => {
    expect(filterCommands(make(), 'go lib').map((c) => c.id)).toEqual(['go-library']);
    expect(filterCommands(make(), 'preferences').map((c) => c.id)).toEqual(['go-settings']);
    expect(filterCommands(make(), 'zzz')).toEqual([]);
  });

  it('ranks a label that starts with the query first', () => {
    expect(filterCommands(make(), 'theme')[0].id).toBe('theme-dark');
  });
});

describe('CommandPalette', () => {
  it('is a combobox controlling a listbox, with the first option active', async () => {
    render(CommandPalette, { open: true, commands: make() });
    const input = await screen.findByRole('combobox', { name: 'Search actions' });
    expect(input).toHaveAttribute('aria-autocomplete', 'list');
    expect(input).toHaveAttribute('aria-expanded', 'true');
    const list = screen.getByRole('listbox', { name: 'Actions' });
    expect(input).toHaveAttribute('aria-controls', list.id);
    const options = screen.getAllByRole('option');
    expect(options).toHaveLength(3);
    expect(input).toHaveAttribute('aria-activedescendant', options[0].id);
    expect(options[0]).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('status')).toHaveTextContent('3 actions available.');
  });

  it('moves the active option with the arrow keys and runs it on Enter', async () => {
    const commands = make();
    render(CommandPalette, { open: true, commands });
    const input = await screen.findByRole('combobox');
    const user = userEvent.setup();
    await user.click(input);
    await user.keyboard('{ArrowDown}{ArrowDown}');
    expect(screen.getAllByRole('option')[2]).toHaveAttribute('aria-selected', 'true');
    await user.keyboard('{ArrowDown}');
    expect(screen.getAllByRole('option')[0]).toHaveAttribute('aria-selected', 'true'); // wraps
    await user.keyboard('{ArrowUp}{Enter}');
    expect(commands[2].run).toHaveBeenCalledOnce();
  });

  it('filters as you type, announces the count, and keeps the empty message outside the listbox', async () => {
    render(CommandPalette, { open: true, commands: make() });
    const user = userEvent.setup();
    await user.type(await screen.findByRole('combobox'), 'set');
    expect(screen.getAllByRole('option')).toHaveLength(1);
    expect(screen.getByRole('status')).toHaveTextContent('1 action available.');
    await user.clear(screen.getByRole('combobox'));
    await user.type(screen.getByRole('combobox'), 'qqq');
    const list = document.getElementById('pal-list')!;
    expect(list.hidden).toBe(true);
    const empty = screen.getByText(/No action matches "qqq"/);
    expect(list.contains(empty)).toBe(false);
    expect(screen.getByRole('combobox')).not.toHaveAttribute('aria-activedescendant');
    expect(screen.getByRole('status')).toHaveTextContent('No actions match.');
  });

  it('runs an option when it is clicked', async () => {
    const commands = make();
    render(CommandPalette, { open: true, commands });
    await userEvent.setup().click(await screen.findByRole('option', { name: 'Go to Settings' }));
    expect(commands[1].run).toHaveBeenCalledOnce();
  });
});
