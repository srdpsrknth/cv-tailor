export type CopyResult = 'copied' | 'selected';

/**
 * Copy text for pasting into a portal. If the browser refuses (no permission, an insecure
 * context), try the older command; if that fails too, select the text in `field` so the
 * person can press the copy shortcut, and say so. It never fails silently.
 */
export async function copyText(text: string, field?: HTMLTextAreaElement | null): Promise<CopyResult> {
  try {
    await navigator.clipboard.writeText(text);
    return 'copied';
  } catch {
    // Fall through to the selection fallback.
  }
  if (field) {
    try {
      field.focus();
      field.select();
      if (document.execCommand('copy')) return 'copied';
    } catch {
      // The selection below is the last resort.
    }
    field.focus();
    field.select();
  }
  return 'selected';
}
