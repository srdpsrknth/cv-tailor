import { execSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { defineConfig } from '@playwright/test';

// Parallel worktrees share one machine: CVTAILOR_E2E_PORT_OFFSET moves every port at once, and
// CVTAILOR_E2E_PORT / CVTAILOR_E2E_API_PORT / CVTAILOR_E2E_NEWAPP_PORT / CVTAILOR_E2E_PROFILE_PORT / CVTAILOR_E2E_ANSWERS_PORT move one port each.
const env = process.env;
const OFFSET = Number(env.CVTAILOR_E2E_PORT_OFFSET ?? 0);
const PORT = Number(env.CVTAILOR_E2E_PORT ?? 4173 + OFFSET);
const API_PORT = Number(env.CVTAILOR_E2E_API_PORT ?? 8765 + OFFSET);
const NEWAPP_PORT = Number(env.CVTAILOR_E2E_NEWAPP_PORT ?? 8766 + OFFSET);
// WP10: its own server and store, because its tests edit the profile and the key check is stubbed.
const PROFILE_PORT = Number(env.CVTAILOR_E2E_PROFILE_PORT ?? 8767 + OFFSET);
// WP9: its own server and store, because its tests change answers-only applications.
const ANSWERS_PORT = Number(env.CVTAILOR_E2E_ANSWERS_PORT ?? 8768 + OFFSET);

// The workspace tests run the real FastAPI app over a fresh synthetic store (web/tests/e2e/server).
// Python: $CVTAILOR_PYTHON, else the repository's .venv (bin/python on macOS and Linux,
// Scripts\python.exe on Windows), else python3 on PATH (python on Windows, where python3 is
// often the Microsoft Store alias).
const root = resolve(import.meta.dirname, '..');
const venv = ['.venv/bin/python', '.venv/Scripts/python.exe'].map((p) => resolve(root, p)).find(existsSync);
const python = process.env.CVTAILOR_PYTHON ?? venv ?? (process.platform === 'win32' ? 'python' : 'python3');
// Building the UI and the synthetic store (which renders a CV with pdflatex) is slower on CI's
// macOS and Windows runners.
const SERVER_TIMEOUT = Number(env.CVTAILOR_E2E_SERVER_TIMEOUT_MS ?? 180_000);

// One build serves every project: the five servers differ in their store, never in the UI they serve.
// Building here, once, replaces five builds that ran at the same time and fought over the CPU. The flag
// keeps the Playwright workers, which load this file again, from building a second time.
// Outside test-results/, which Playwright empties at the start of a run.
const DIST = '.e2e-dist';
if (!env.CVTAILOR_E2E_DIST_BUILT && !env.CVTAILOR_E2E_SKIP_BUILD) {
  execSync(`npx vite build --outDir ${DIST} --emptyOutDir --logLevel error`, { cwd: import.meta.dirname, stdio: 'inherit' });
  env.CVTAILOR_E2E_DIST_BUILT = '1';
}

export default defineConfig({
  testDir: 'tests/e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    // CI installs Playwright's Chromium; locally an installed Google Chrome avoids a download.
    channel: process.env.CI ? undefined : 'chrome',
  },
  projects: [
    // The shell against the fixture mock, served by `vite preview`.
    { name: 'shell', testMatch: /[\\/](behaviour|layout)\.spec\.ts$/, use: { baseURL: `http://localhost:${PORT}/app/` } },
    // The workspace against the real /api/v2. Tests share one store and change it (one switches the
    // server-remembered candidate; workspace-revise.spec.ts, WP7, edits the profile and the claims), so they
    // run in order, one file at a time. Files run alphabetically, so workspace-revise.spec.ts goes last,
    // after the read-mostly specs. It used to be a second project that depended on this one; Playwright
    // starts a dependent project only after every independent project has finished, which kept the
    // 23 seconds of revise tests from overlapping the (longer) newapp project.
    {
      name: 'workspace',
      testMatch: /workspace-(?!answers).*\.spec\.ts/,
      fullyParallel: false,
      workers: 1,
      use: { baseURL: `http://localhost:${API_PORT}/app/` },
    },
    // New application (WP6): its own server and store, with country rules and a stub for the paid run.
    {
      name: 'newapp',
      testMatch: /newapp\.spec\.ts$/,
      fullyParallel: false,
      use: { baseURL: `http://localhost:${NEWAPP_PORT}/app/` },
    },
    // Profile editor and Settings against the real /api/v2 with a stubbed key check (no network).
    {
      name: 'profile',
      testMatch: /[\\/](profile|settings)-[^\\/]*\.spec\.ts$/,
      fullyParallel: false,
      use: { baseURL: `http://localhost:${PROFILE_PORT}/app/` },
    },
    // Portal answers (WP9): its own server and store with five answers-only applications.
    {
      name: 'answers',
      testMatch: /workspace-answers\.spec\.ts$/,
      fullyParallel: false,
      use: { baseURL: `http://localhost:${ANSWERS_PORT}/app/` },
    },
  ],
  // Tests run against fresh builds in scratch folders, so they never depend on a stale web/dist.
  webServer: [
    {
      command: `npx vite preview --outDir ${DIST} --port ${PORT} --strictPort`,
      url: `http://localhost:${PORT}/app/`,
      reuseExistingServer: false,
      timeout: Math.max(120_000, SERVER_TIMEOUT),
    },
    {
      command: `"${python}" tests/e2e/server/serve.py --dist ${DIST} --port ${API_PORT}`,
      url: `http://localhost:${API_PORT}/app/`,
      reuseExistingServer: false,
      timeout: SERVER_TIMEOUT,
    },
    {
      command: `"${python}" tests/e2e/server/serve.py --newapp --dist ${DIST} --port ${NEWAPP_PORT}`,
      url: `http://localhost:${NEWAPP_PORT}/app/`,
      reuseExistingServer: false,
      timeout: SERVER_TIMEOUT,
    },
    {
      command: `"${python}" tests/e2e/server/serve.py --dist ${DIST} --port ${PROFILE_PORT} --stub-key-check`,
      url: `http://localhost:${PROFILE_PORT}/app/`,
      reuseExistingServer: false,
      timeout: SERVER_TIMEOUT,
    },
    {
      command: `"${python}" tests/e2e/server/serve.py --answers --dist ${DIST} --port ${ANSWERS_PORT}`,
      url: `http://localhost:${ANSWERS_PORT}/app/`,
      reuseExistingServer: false,
      timeout: SERVER_TIMEOUT,
    },
  ],
});
