<script lang="ts">
  import { counterLabel, counterState, type CounterUnit } from '../../lib/counter';

  /**
   * The one character counter (ACCEPTANCE.md): visible "N / limit, over by N", plus a polite
   * status that speaks only after typing pauses. The limit always comes from the API.
   */
  let { text, limit, id, unit = 'characters' }: { text: string; limit: number; id: string; unit?: CounterUnit } = $props();

  const measured = $derived(counterState(text, limit, unit));
  const label = $derived(counterLabel(measured));
  let spoken = $state('');
  let first = true;

  $effect(() => {
    const next = label;
    // Opening the editor is announced by the card; the counter speaks once typing changes it.
    if (first) { first = false; return; }
    const timer = setTimeout(() => { spoken = next; }, 700);
    return () => clearTimeout(timer);
  });
</script>

<span class="num counter" class:over={measured.over > 0} {id}>{label}</span>
<span class="vh" role="status" aria-live="polite">{spoken}</span>
