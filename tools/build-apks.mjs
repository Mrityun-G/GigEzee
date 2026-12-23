// Builds two Android test APKs from the same code: one member app, one
// partner app. The partner build sets VITE_PORTAL=partner, which is what
// /partner does on the web (see PORTAL in src/context/AppContext.jsx).
//
//   npm run apk                       (the API in .env.production's VITE_BACKEND_URL)
//   BACKEND=http://192.168.1.5:8001 npm run apk     (any other API)
//   BACKEND=local npm run apk         (the backend on this laptop, same Wi-Fi)
//
// They land in apks/ as gigezee-member.apk and gigezee-partner.apk.
import { spawnSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { networkInterfaces } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const strings = join(root, 'android/app/src/main/res/values/strings.xml');
const builtApk = join(root, 'android/app/build/outputs/apk/debug/app-debug.apk');
const outDir = join(root, 'apks');
const firebaseSettings = join(root, 'android/app/google-services.json');

// This machine on the Wi-Fi, so a phone can reach the backend here
const lanIp = () => {
  for (const addresses of Object.values(networkInterfaces())) {
    for (const address of addresses || []) {
      if (address.family === 'IPv4' && !address.internal) return address.address;
    }
  }
  return '127.0.0.1';
};

// VITE_BACKEND_URL from .env.production: the deployed API the released
// apps must talk to (the Google Cloud Run API since December 2026)
const productionBackend = () => {
  try {
    const line = readFileSync(join(root, '.env.production'), 'utf8')
      .split(/\r?\n/)
      .find((l) => /^\s*VITE_BACKEND_URL\s*=/.test(l));
    return line ? line.split('=').slice(1).join('=').trim().replace(/^["']|["']$/g, '') : '';
  } catch {
    return '';
  }
};

const backend = process.env.BACKEND === 'local'
  ? `http://${lanIp()}:8001`
  : process.env.BACKEND || productionBackend() || `http://${lanIp()}:8001`;

const run = (command, args, env) => {
  const result = spawnSync(command, args, {
    cwd: root,
    stdio: 'inherit',
    shell: true,
    env: { ...process.env, ...env }
  });

  if (result.status !== 0) {
    // Thrown, not process.exit(), so the project files are put back below
    throw new Error(`FAILED: ${command} ${args.join(' ')}`);
  }
};

const APPS = [
  { portal: 'member', id: 'in.gigezee.app', name: 'GigEzee', file: 'gigezee-member.apk' },
  { portal: 'partner', id: 'in.gigezee.partner', name: 'GigEzee Partner', file: 'gigezee-partner.apk' }
];

// The build stops if google-services.json doesn't list an app's id. When the
// file is older than the partner app's own registration, the partner app
// borrows the customer app's entry: Google sign-in still works, because it
// goes by the id and fingerprint registered in Firebase, and crash reports
// arrive under the customer app.
const withEveryApp = (json) => {
  const settings = JSON.parse(json);
  const idOf = (client) => client.client_info.android_client_info?.package_name;

  for (const { id, portal } of APPS) {
    if (settings.client.some((client) => idOf(client) === id)) continue;

    const borrowed = structuredClone(settings.client.find((client) => idOf(client) === APPS[0].id));
    borrowed.client_info.android_client_info.package_name = id;
    settings.client.push(borrowed);
    console.log(`google-services.json has no ${id}: the ${portal} app uses the customer app's entry.`);
  }

  return JSON.stringify(settings, null, 2);
};

const originalStrings = readFileSync(strings, 'utf8');
const originalFirebase = existsSync(firebaseSettings) ? readFileSync(firebaseSettings, 'utf8') : null;

mkdirSync(outDir, { recursive: true });

console.log(`\nBoth apps will talk to: ${backend}`);
if (backend.startsWith('http://')) {
  console.log('A phone can only reach that while it is on the same Wi-Fi.\n');
}

if (originalFirebase) {
  console.log('Crash reports: on (Firebase Crashlytics).');
} else {
  console.log('Crash reports: OFF. android/app/google-services.json is missing;');
  console.log('docs/ANDROID-CRASH-REPORTS.md says where to get it.');
}

try {
  if (originalFirebase) writeFileSync(firebaseSettings, withEveryApp(originalFirebase));

  for (const app of APPS) {
    console.log(`\n=== Building the ${app.portal} app ===`);

    // The name is what tells the two apart on the home screen
    writeFileSync(
      strings,
      originalStrings
        .replace(/(<string name="app_name">)[^<]*/, `$1${app.name}`)
        .replace(/(<string name="title_activity_main">)[^<]*/, `$1${app.name}`)
        .replace(/(<string name="(?:package_name|custom_url_scheme)">)[^<]*/g, `$1${app.id}`)
    );

    run('npx', ['vite', 'build', '--logLevel', 'error'], {
      VITE_PORTAL: app.portal,
      VITE_BACKEND_URL: backend
    });

    run('npx', ['cap', 'sync', 'android']);
    const gradlew = process.platform === 'win32' ? 'android/gradlew.bat' : 'android/gradlew';
    run(join(root, gradlew), ['-p', 'android', 'assembleDebug', `-PgigezeeAppId=${app.id}`]);

    copyFileSync(builtApk, join(outDir, app.file));
    console.log(`BUILT ${app.file}`);
  }
} finally {
  // Never leave the project renamed
  writeFileSync(strings, originalStrings);
  if (originalFirebase) writeFileSync(firebaseSettings, originalFirebase);
}

console.log('\nDone. Both can be installed on one phone:');
for (const app of APPS) console.log(`   ${join(outDir, app.file)}`);
