import { defineConfig } from '@playwright/test';

// Runs against a deployment that is up (docker compose up). The tests act on the simulated machines and change their state.
export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  timeout: 45_000,
  expect: { timeout: 15_000 },
  reporter: 'list',
  use: { baseURL: process.env.MIP_URL ?? 'https://localhost:8443', ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 }, trace: 'retain-on-failure' },
});
