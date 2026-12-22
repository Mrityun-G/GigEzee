import assert from 'node:assert/strict';
// Checks what the Android apps hand to Firebase Crashlytics, and that the
// website hands it nothing (src/lib/crashlytics.js). Run with: npm test

// A stand-in Android app: Capacitor's native bridge, recording each call
let native = false;
let broken = false;
const calls = [];

globalThis.window = globalThis;
globalThis.Capacitor = { isNativePlatform: () => native };

const { registerPlugin } = await import('@capacitor/core');
assert.ok(registerPlugin);
globalThis.Capacitor.isNativePlatform = () => native;
globalThis.Capacitor.getPlatform = () => 'android';
globalThis.Capacitor.PluginHeaders = [{
  name: 'FirebaseCrashlytics',
  methods: ['setCustomKey', 'recordException'].map((name) => ({ name, rtype: 'promise' }))
}];
globalThis.Capacitor.nativePromise = async (_plugin, method, options) => {
  if (broken) throw new Error('Default FirebaseApp is not initialized');
  calls.push({ method, options });
};

const { parseStack, sendToCrashlytics, startCrashlytics } = await import('../src/lib/crashlytics.js');

let n = 0;
const t = async (name, fn) => { calls.length = 0; await fn(); n++; console.log('PASS', name); };
const report = {
  message: 'boom',
  stack: 'Error: boom\n    at load (https://localhost/assets/index-a1.js:3:120)',
  source: 'window',
  screen: 'home',
  app_version: 'dev'
};

await t('the website sends nothing', async () => {
  await startCrashlytics('member');
  await sendToCrashlytics(report);
  assert.deepEqual(calls, []);
});

await t('the Android app says which app it is', async () => {
  native = true;
  await startCrashlytics('partner');
  assert.deepEqual(calls, [
    { method: 'setCustomKey', options: { key: 'app', value: 'partner', type: 'string' } }
  ]);
});

await t('an error goes over with its frames, app and screen, and no account', async () => {
  await sendToCrashlytics({ ...report, user_id: 'secret' });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].method, 'recordException');
  assert.deepEqual(calls[0].options, {
    message: 'boom',
    stacktrace: [{ functionName: 'load', fileName: 'index-a1.js (col 120)', lineNumber: 3 }],
    keysAndValues: [
      { key: 'app', value: 'partner', type: 'string' },
      { key: 'source', value: 'window', type: 'string' },
      { key: 'screen', value: 'home', type: 'string' },
      { key: 'app_version', value: 'dev', type: 'string' }
    ]
  });
});

await t('an app built without Firebase settings carries on', async () => {
  broken = true;
  await startCrashlytics('member');
  await sendToCrashlytics(report);
  broken = false;
});

await t('reads frames without a name, and skips lines that are not frames', () => {
  assert.deepEqual(
    parseStack('Error: x\n    at https://localhost/assets/a.js:1:2\n--- component stack ---\n    at Home (https://localhost/assets/b.js:4:5)'),
    [
      { functionName: '(anonymous)', fileName: 'a.js (col 2)', lineNumber: 1 },
      { functionName: 'Home', fileName: 'b.js (col 5)', lineNumber: 4 }
    ]
  );
  assert.deepEqual(parseStack(null), []);
});

console.log(`\n${n} checks passed`);
