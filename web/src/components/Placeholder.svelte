<script lang="ts">
  let { title, children }: { title: string; children?: import('svelte').Snippet } = $props();
</script>

<section class="view stub" aria-labelledby="screen-title">
  <h1 id="screen-title" tabindex="-1">{title}</h1>
  {@render children?.()}
</section>
