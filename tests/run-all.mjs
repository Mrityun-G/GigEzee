// Runs every test: the app build, the booking screen logic and the
// server logic. The server tests use a temporary in-memory database, so
// the real Supabase data is never touched.
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');

const venvPython = join(
  root,
  'backend',
  '.venv',
  process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python'
);
const python = existsSync(venvPython) ? venvPython : 'python';

const steps = [
  // Built into a temporary folder so the real dist/ is left alone
  ['1. Building the app', 'npx', [
    'vite', 'build', '--logLevel', 'error', '--emptyOutDir',
    '--outDir', `"${join(tmpdir(), 'gigezee-test-build')}"`
  ], root],
  ['2. Booking screen tests', process.execPath, ['tests/bookFor.test.mjs'], root],
  ['3. App reload tests', process.execPath, ['tests/chunkReload.test.mjs'], root],
  ['4. Android crash report tests', process.execPath, ['tests/crashlytics.test.mjs'], root],
  ['5. Server tests', python, ['-W', 'ignore', 'tests/test_booking_for.py'], join(root, 'backend')],
  ['6. AI diagnosis tests', python, ['-W', 'ignore', 'tests/test_diagnosis.py'], join(root, 'backend')],
  ['7. Job photo tests', python, ['-W', 'ignore', 'tests/test_photo.py'], join(root, 'backend')],
  ['8. Nearby partner tests', python, ['-W', 'ignore', 'tests/test_nearby_partners.py'], join(root, 'backend')],
  ['9. Open booking tests', python, ['-W', 'ignore', 'tests/test_open_booking.py'], join(root, 'backend')],
  ['10. GST and ID check tests', python, ['-W', 'ignore', 'tests/test_gst_and_id_check.py'], join(root, 'backend')],
  ['11. Working hours tests', python, ['-W', 'ignore', 'tests/test_working_hours.py'], join(root, 'backend')],
  ['12. Admin dashboard tests', python, ['-W', 'ignore', 'tests/test_admin_dashboard.py'], join(root, 'backend')],
  ['13. Marketplace workflow tests', python, ['-W', 'ignore', 'tests/test_marketplace.py'], join(root, 'backend')],
  ['14. Security regression tests', python, ['-W', 'ignore', 'tests/test_security_regressions.py'], join(root, 'backend')],
  ['15. Security hardening tests', python, ['-W', 'ignore', 'tests/test_hardening.py'], join(root, 'backend')],
  ['15. Job photo link tests', process.execPath, ['tests/photoLinks.test.mjs'], root],
  ['16. Arrival and cancelled job tests', process.execPath, ['tests/orderStatus.test.mjs'], root],
  ['17. Compulsory phone number tests', process.execPath, ['tests/phoneRequired.test.mjs'], root],
  ['18. Android Google sign-in tests', process.execPath, ['tests/nativeGoogle.test.mjs'], root],
  ['19. Job request tests', python, ['-W', 'ignore', 'tests/test_job_requests.py'], join(root, 'backend')],
  ['20. Job list tests', process.execPath, ['tests/jobs.test.mjs'], root],
  ['21. Map and address search tests', process.execPath, ['tests/maps.test.mjs'], root],
  ['22. Android location tests', process.execPath, ['tests/androidLocation.test.mjs'], root],
  ['23. Automatic location tests', process.execPath, ['tests/autoLocation.test.mjs'], root],
  ['24. Background location tests', process.execPath, ['tests/backgroundLocation.test.mjs'], root],
  ['25. FAQ translation tests', process.execPath, ['tests/faqTranslations.test.mjs'], root],
  ['26. Google Cloud spending tests', python, ['-W', 'ignore', 'tests/test_cloud_spending.py'], join(root, 'backend')],
  ['27. Speech-to-text tests', python, ['-W', 'ignore', 'tests/test_speech.py'], join(root, 'backend')],
  ['28. Voice words tests', process.execPath, ['tests/voiceWords.test.mjs'], root]
];

// The server tests build their own throwaway database, but a few settings
// lookups open app.database's engine, which backend/.env points at the
// live Supabase. This address can't connect to anything (SQLite refuses
// the Postgres connection options), so those lookups fall back to the
// built-in defaults at once and the live database is never read.
const NO_LIVE_DATABASE = `sqlite:///${join(tmpdir(), 'gigezee-tests-never-live.sqlite').replace(/\\/g, '/')}`;

let failed = 0;

for (const [title, command, args, cwd] of steps) {
  console.log(`\n=== ${title} ===`);

  const result = spawnSync(command, args, {
    cwd,
    stdio: 'inherit',
    shell: command === 'npx',
    env: {
      ...process.env,
      PYTHONIOENCODING: 'utf-8',
      DATABASE_URL: NO_LIVE_DATABASE,
      // Firebase, Razorpay, Supabase Storage, SMS and email refuse to
      // start (app/config.py), whatever keys backend/.env holds
      GIGEZEE_NO_LIVE_SERVICES: '1'
    }
  });

  if (result.status !== 0) {
    failed += 1;
    console.log(`FAILED: ${title}`);
  } else if (title.startsWith('1.')) {
    console.log('PASS app builds with no errors');
  }
}

console.log(failed ? `\n${failed} step(s) failed` : '\nALL TESTS PASSED');
process.exit(failed ? 1 : 0);
