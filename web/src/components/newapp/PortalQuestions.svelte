<script lang="ts">
  import type { NewAppStore } from '../../lib/newapp.svelte';

  /**
   * The portal's own questions, pasted with the posting (WP12). They are saved as the new
   * application's answer sheet when the run creates it. Drafting answers stays a separate,
   * confirmed paid action in the workspace, so nothing here costs anything.
   */
  let { store }: { store: NewAppStore } = $props();

  const status = $derived.by(() => {
    if (store.questionsText.trim() === '') return 'Optional. Separate questions with a blank line. Answers are drafted later, in the workspace, only if you ask.';
    if (store.questionsError) return '';
    if (store.questionCount === null) return 'Reading the questions.';
    return `${store.questionCount} ${store.questionCount === 1 ? 'question' : 'questions'} read. They are saved with the application; drafting answers is a separate paid step.`;
  });
</script>

<details class="na-block na-questions" open={store.questionsText.trim() !== '' || undefined}>
  <summary><h2>Portal questions <span class="muted">(optional)</span></h2></summary>
  <div class="f">
    <label for="np-questions">Questions from the application portal</label>
    <textarea id="np-questions" class="na-q" value={store.questionsText} oninput={(e) => store.setQuestions(e.currentTarget.value)}
      spellcheck="false" aria-describedby="np-questions-help np-questions-problem" aria-invalid={store.questionsError ? 'true' : undefined}></textarea>
    <span class="help" id="np-questions-help" role="status" aria-live="polite">{status}</span>
    <p class="na-problem" id="np-questions-problem" role="alert">{store.questionsError}</p>
  </div>
</details>
