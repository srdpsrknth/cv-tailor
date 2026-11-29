import { parseHash } from './routes';

/** Hash router: `#desk`, `#library`, ... `current` is null for an unknown hash (shown as "not found"). */
export class Router {
  current = $state<string | null>(parseHash(globalThis.location?.hash ?? ''));

  start(onChange: (id: string | null) => void): () => void {
    const handler = () => {
      this.current = parseHash(location.hash);
      onChange(this.current);
    };
    addEventListener('hashchange', handler);
    return () => removeEventListener('hashchange', handler);
  }
}
