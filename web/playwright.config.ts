import { defineConfig } from '@playwright/test';

const PORT = 4173;

export default defineConfig({
  testDir: 'tests/e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: `http://localhost:${PORT}/app/`,
    // CI installs Playwright's Chromium; locally an installed Google Chrome avoids a download.
    channel: process.env.CI ? undefined : 'chrome',
  },
  // Tests run against a fresh build in a scratch folder, so they never depend on a stale web/dist.
  webServer: {
    command: `npx vite build --outDir test-results/dist --emptyOutDir && npx vite preview --outDir test-results/dist --port ${PORT} --strictPort`,
    url: `http://localhost:${PORT}/app/`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
