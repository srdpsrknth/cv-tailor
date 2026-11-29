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

/** `#library` or `#/library` (with anything after a second slash ignored) maps to a route id, or null if unknown. */
export function parseHash(hash: string): string | null {
  const id = hash.replace(/^#\/?/, '').split(/[/?]/)[0];
  if (id === '') return DEFAULT_ROUTE;
  return ROUTES.some((r) => r.id === id) ? id : null;
}

export function pageTitle(screen: string, candidateName: string | null): string {
  return candidateName ? `${screen} · ${candidateName} · CV Tailor` : `${screen} · CV Tailor`;
}
