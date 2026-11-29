import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { defineConfig } from '@playwright/test';

// Ports can be moved with these variables when several worktrees run the e2e suite at once.
const PORT = Number(process.env.CVTAILOR_E2E_PORT ?? 4173);
const API_PORT = Number(process.env.CVTAILOR_E2E_API_PORT ?? 8765);
const PROFILE_PORT = Number(process.env.CVTAILOR_E2E_PROFILE_PORT ?? 8766); // WP10: its own server and store, because its tests edit the profile and the key check is stubbed

// The workspace tests run the real FastAPI app over a fresh synthetic store (web/tests/e2e/server).
// Python: $CVTAILOR_PYTHON, else the repository's .venv, else python3 on PATH.
const root = resolve(import.meta.dirname, '..');
const venv = ['.venv/bin/python', '.venv/Scripts/python.exe'].map((p) => resolve(root, p)).find(existsSync);
const python = process.env.CVTAILOR_PYTHON ?? venv ?? 'python3';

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
    // The workspace against the real /api/v2. Tests share one store and change it, so they run in order.
    {
      name: 'workspace',
      testMatch: /workspace-.*\.spec\.ts/,
      fullyParallel: false,
      use: { baseURL: `http://localhost:${API_PORT}/app/` },
    },
    // Profile editor and Settings against the real /api/v2 with a stubbed key check (no network).
    {
      name: 'profile',
      testMatch: /[\\/](profile|settings)-[^\\/]*\.spec\.ts$/,
      fullyParallel: false,
      use: { baseURL: `http://localhost:${PROFILE_PORT}/app/` },
    },
  ],
  // Tests run against fresh builds in scratch folders, so they never depend on a stale web/dist.
  webServer: [
    {
      command: `npx vite build --outDir test-results/dist --emptyOutDir && npx vite preview --outDir test-results/dist --port ${PORT} --strictPort`,
      url: `http://localhost:${PORT}/app/`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `npx vite build --outDir test-results/dist-api --emptyOutDir --logLevel error && "${python}" tests/e2e/server/serve.py --dist test-results/dist-api --port ${API_PORT}`,
      url: `http://localhost:${API_PORT}/app/`,
      reuseExistingServer: false,
      timeout: 180_000,
    },
    {
      command: `npx vite build --outDir test-results/dist-profile --emptyOutDir --logLevel error && "${python}" tests/e2e/server/serve.py --dist test-results/dist-profile --port ${PROFILE_PORT} --stub-key-check`,
      url: `http://localhost:${PROFILE_PORT}/app/`,
      reuseExistingServer: false,
      timeout: 180_000,
    },
  ],
});
