// Browser tests (npm run test:e2e). Everything runs locally:
//
//   :8011  backend/tests/dev_admin_demo.py   seeded throwaway SQLite, signed in
//                                            as the demo Super Admin
//   :8012  the same demo, signed in as an ordinary customer (cust-1)
//   :5174  the admin portal (vite.admin.config.js) against :8011
//   :5175  the admin portal against :8012
//   :5173  the customer app, against :8011 for its public settings
//
// The demo API never connects to Supabase or Firebase, and with
// GIGEZEE_NO_LIVE_SERVICES=1 nothing in the backend can. Customer and
// partner flows that need a real Firebase sign-in are covered at API level
// by backend/tests (see reports/END_TO_END_TEST_REPORT.md).
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { defineConfig, devices } from '@playwright/test';

const python = process.platform === 'win32'
  ? 'backend\\.venv\\Scripts\\python.exe'
  : 'backend/.venv/bin/python';

const noLive = {
  GIGEZEE_NO_LIVE_SERVICES: '1',
  DATABASE_URL: `sqlite:///${join(tmpdir(), 'gigezee-tests-never-live.sqlite').replace(/\\/g, '/')}`,
  PYTHONIOENCODING: 'utf-8'
};

const demoApi = (port, extra = {}) => ({
  command: `${python} -W ignore backend/tests/dev_admin_demo.py`,
  url: `http://127.0.0.1:${port}/health`,
  env: { ...noLive, GIGEZEE_DEMO_PORT: String(port), ...extra },
  reuseExistingServer: false,
  timeout: 120000
});

// Each portal gets its own Vite dependency cache: two dev servers sharing
// one invalidate each other's files and the page comes up blank
const portal = (port, api) => ({
  command: `npx vite --config vite.admin.config.js --port ${port} --strictPort`,
  url: `http://localhost:${port}/`,
  env: {
    VITE_ADMIN_DEMO: '1',
    VITE_BACKEND_URL: `http://127.0.0.1:${api}`,
    GIGEZEE_VITE_CACHE_DIR: `node_modules/.vite-admin-${port}`
  },
  reuseExistingServer: false,
  timeout: 120000
});

export default defineConfig({
  testDir: 'tests/e2e',
  timeout: 60000,
  expect: { timeout: 15000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list'], ['json', { outputFile: 'reports/e2e-results.json' }]],
  use: {
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure'
  },
  webServer: [
    demoApi(8011),
    demoApi(8012, { GIGEZEE_DEMO_AS: 'customer' }),
    portal(5174, 8011),
    portal(5175, 8012),
    {
      command: 'npx vite --port 5173 --strictPort',
      url: 'http://localhost:5173/',
      env: { VITE_BACKEND_URL: 'http://127.0.0.1:8011' },
      reuseExistingServer: false,
      timeout: 120000
    }
  ],
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1366, height: 900 } } }
  ]
});
