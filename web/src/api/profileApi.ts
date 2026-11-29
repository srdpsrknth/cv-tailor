/**
 * The Profile editor and Settings part of the API client (WP10): types, the real client and
 * the fixture mock, kept in one file so the shared client files only gain one line each.
 */
import profileFixture from './fixtures/profile.json';
import type {
  KeyVerification,
  ProfileEditPlanOut,
  ProfileEditResultOut,
  SectionsResponse,
  SettingsResponse,
  SetupChecksResponse,
  SidecarsResponse,
} from './generated';
import { ApiError } from './http';
import { applyOperations, clone, type Doc, type EditOperation, pathLabel } from '../lib/profileedit';

export interface ProfileSettingsApi {
  /** The full validated profile, as the editor starts from it. */
  getProfileDocument(profileId: string): Promise<Doc>;
  getProfileSections(profileId: string): Promise<SectionsResponse>;
  getProfileSidecars(profileId: string): Promise<SidecarsResponse>;
  /** What these operations would change. Writes nothing. Rejects with problems on a validation error. */
  planProfileEdit(profileId: string, operations: EditOperation[]): Promise<ProfileEditPlanOut>;
  /** Writes the edit after a backup. `baseSha256` makes a changed-since-planned file a 409. */
  applyProfileEdit(profileId: string, operations: EditOperation[], baseSha256: string): Promise<ProfileEditResultOut>;
  getSettings(): Promise<SettingsResponse>;
  /** Contacts the provider's key check. Free. Never returns the key. */
  verifyKey(): Promise<KeyVerification>;
  getSetupChecks(): Promise<SetupChecksResponse>;
}

type Request = <T>(method: string, path: string, body?: unknown) => Promise<T>;
const enc = encodeURIComponent;

export function createProfileSettingsHttp(request: Request): ProfileSettingsApi {
  const p = (id: string) => `/profiles/${enc(id)}`;
  return {
    getProfileDocument: (id) => request<Doc>('GET', `${p(id)}/document`),
    getProfileSections: (id) => request<SectionsResponse>('GET', `${p(id)}/sections`),
    getProfileSidecars: (id) => request<SidecarsResponse>('GET', `${p(id)}/sidecars`),
    planProfileEdit: (id, operations) => request<ProfileEditPlanOut>('POST', `${p(id)}/edits/plan`, { operations }),
    applyProfileEdit: (id, operations, base) =>
      request<ProfileEditResultOut>('POST', `${p(id)}/edits/apply`, { operations, expected_base_sha256: base }),
    getSettings: () => request<SettingsResponse>('GET', '/settings'),
    verifyKey: () => request<KeyVerification>('POST', '/settings/verify-key'),
    getSetupChecks: () => request<SetupChecksResponse>('GET', '/setup/checks'),
  };
}

export interface ProfileMockOptions {
  /** Make the key check answer `failed` (or `missing`) instead of `verified`. */
  keyResult?: 'verified' | 'failed' | 'missing';
  /** Make the next apply fail as if the file changed on disk. */
  stale?: boolean;
}

/** A tiny stand-in validator: just enough to exercise the field-error path. The server is the real one. */
function problemsFor(doc: Doc): { path: string; message: string }[] {
  const out: { path: string; message: string }[] = [];
  const identity = (doc.identity ?? {}) as Record<string, unknown>;
  if (!String(identity.full_name ?? '').trim()) out.push({ path: pathLabel(['identity', 'full_name']), message: 'Field required' });
  if (!String(identity.email ?? '').includes('@')) out.push({ path: pathLabel(['identity', 'email']), message: 'Enter an email address, for example name@example.com.' });
  return out;
}

export function createProfileSettingsMock(options: ProfileMockOptions, wait: () => Promise<void>): ProfileSettingsApi {
  let document = clone(profileFixture.document) as Doc;
  let version = 1;
  const sha = () => `mock-sha-${version}`;
  const plan = (operations: EditOperation[], dryRun: boolean): ProfileEditPlanOut => {
    const next = applyOperations(document, operations);
    const problems = problemsFor(next);
    if (problems.length) throw new ApiError(422, 'profile_edit_invalid', 'The edit was not valid.', problems);
    const changes = operations.map((op) => ({ path: pathLabel(op.path), kind: op.op, before: null, after: op.value ?? null }));
    const diff = operations.map((op) => `@@ ${pathLabel(op.path)} @@\n${op.op} ${JSON.stringify(op.value ?? null)}`).join('\n');
    return { changed: operations.length > 0, changes, diff, approach: 'targeted-edit', warnings: [], base_sha256: sha(), new_sha256: `mock-sha-${version + 1}`, dry_run: dryRun };
  };
  return {
    async getProfileDocument() { await wait(); return clone(document); },
    async getProfileSections() { await wait(); return clone(profileFixture.sections) as SectionsResponse; },
    async getProfileSidecars() { await wait(); return clone(profileFixture.sidecars) as SidecarsResponse; },
    async planProfileEdit(_id, operations) { await wait(); return plan(operations, true); },
    async applyProfileEdit(_id, operations, base) {
      await wait();
      if (options.stale || base !== sha()) throw new ApiError(409, 'stale_profile', 'The profile changed since this edit was planned. Reload it and review the edit again.');
      const result = plan(operations, false);
      document = applyOperations(document, operations);
      version += 1;
      return { ...result, written: true, backup: `profile.backup-2026-11-29T10-12-00-${version}.yaml` };
    },
    async getSettings() { await wait(); return clone(profileFixture.settings) as SettingsResponse; },
    async verifyKey() {
      await wait();
      const state = options.keyResult ?? 'verified';
      const s = profileFixture.settings;
      if (state === 'verified') return { state, provider: s.provider, detail: 'verified with OpenRouter key metadata; key limit remaining: $4.25', fix: '', limit_remaining_usd: 4.25 };
      if (state === 'missing') return { state, provider: s.provider, detail: 'OPENROUTER_API_KEY is not set', fix: 'Add OPENROUTER_API_KEY to .env (never commit it).', limit_remaining_usd: null };
      return { state, provider: s.provider, detail: 'OpenRouter key check returned HTTP 401', fix: 'Check OPENROUTER_API_KEY in .env and confirm the provider is reachable.', limit_remaining_usd: null };
    },
    async getSetupChecks() { await wait(); return clone({ checks: profileFixture.checks }) as SetupChecksResponse; },
  };
}
