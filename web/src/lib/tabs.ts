/**
 * ARIA tabs keyboard pattern for a `role="tablist"` element (ACCEPTANCE.md): arrows move and
 * select (automatic activation), Home and End jump to the ends. Roving tabindex is rendered by
 * the component (selected tab 0, others -1); this only handles keys.
 */
export function nextTabIndex(key: string, current: number, count: number, vertical = false): number | null {
  const forward = vertical ? 'ArrowDown' : 'ArrowRight';
  const back = vertical ? 'ArrowUp' : 'ArrowLeft';
  if (key === forward) return (current + 1) % count;
  if (key === back) return (current - 1 + count) % count;
  if (key === 'Home') return 0;
  if (key === 'End') return count - 1;
  return null;
}

export function tabKeys(list: HTMLElement, select: (id: string) => void) {
  const onKey = (event: KeyboardEvent) => {
    const tabs = [...list.querySelectorAll<HTMLElement>('[role="tab"]')];
    const current = tabs.indexOf(document.activeElement as HTMLElement);
    if (current < 0) return;
    // A 2x2 grid still moves in reading order with Left/Right; Up/Down also step through it.
    const step = event.key === 'ArrowDown' ? 'ArrowRight' : event.key === 'ArrowUp' ? 'ArrowLeft' : event.key;
    const next = nextTabIndex(step, current, tabs.length);
    if (next === null) return;
    event.preventDefault();
    tabs[next].focus();
    select(tabs[next].dataset.tab!);
  };
  list.addEventListener('keydown', onKey);
  return { destroy: () => list.removeEventListener('keydown', onKey) };
}
