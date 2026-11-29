export interface RouteDef {
  id: string;
  /** Full label, used for the page title and the h1. */
  label: string;
  /** Short label for narrow phones. */
  short?: string;
}

/** The six top-level screens, in header order. */
export const ROUTES: RouteDef[] = [
  { id: 'desk', label: 'Desk' },
  { id: 'new', label: 'New application', short: 'New' },
  { id: 'jobs', label: 'Jobs' },
  { id: 'library', label: 'Library' },
  { id: 'profile', label: 'Profile' },
  { id: 'settings', label: 'Settings' },
];

export const DEFAULT_ROUTE = 'desk';

/** Screens reached from another screen, not from the header. `nav` is the header item they belong to. */
export const INNER_ROUTES: (RouteDef & { nav: string })[] = [
  { id: 'workspace', label: 'Workspace', nav: 'library' },
];

/** `#library` or `#/library` (with anything after a second slash ignored) maps to a route id, or null if unknown. */
export function parseHash(hash: string): string | null {
  const id = hash.replace(/^#\/?/, '').split(/[/?]/)[0];
  if (id === '') return DEFAULT_ROUTE;
  if (INNER_ROUTES.some((r) => r.id === id)) return id;
  return ROUTES.some((r) => r.id === id) ? id : null;
}

/** The segment after the route id: `#workspace/<job_id>` gives the job id, decoded. */
export function routeParam(hash: string): string | null {
  const rest = hash.replace(/^#\/?/, '').split('?')[0].split('/');
  if (rest.length < 2 || !rest[1]) return null;
  try {
    return decodeURIComponent(rest[1]);
  } catch {
    return null;
  }
}

/** The header item shown as current for a route (an inner screen marks its parent). */
export function navCurrent(id: string | null): string | null {
  return INNER_ROUTES.find((r) => r.id === id)?.nav ?? id;
}

export function workspaceHref(jobId: string): string {
  return `#workspace/${encodeURIComponent(jobId)}`;
}

export function pageTitle(screen: string, candidateName: string | null): string {
  return candidateName ? `${screen} · ${candidateName} · CV Tailor` : `${screen} · CV Tailor`;
}
