import { parseHash, routeParam } from './routes';

/** Hash router: `#desk`, `#library`, ... `current` is null for an unknown hash (shown as "not found"). */
export class Router {
  current = $state<string | null>(parseHash(globalThis.location?.hash ?? ''));
  /** The segment after the route id, for example the job id in `#workspace/<job_id>`. */
  param = $state<string | null>(routeParam(globalThis.location?.hash ?? ''));

  start(onChange: (id: string | null) => void): () => void {
    const handler = () => {
      this.current = parseHash(location.hash);
      this.param = routeParam(location.hash);
      onChange(this.current);
    };
    addEventListener('hashchange', handler);
    return () => removeEventListener('hashchange', handler);
  }
}
