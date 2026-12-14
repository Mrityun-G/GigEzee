import assert from 'node:assert/strict';
// Checks that a tab opened before a release reloads once to pick it up,
// instead of showing "Something went wrong" (src/lib/chunkReload.js).
// Run with: npm test

// A stand-in browser: session storage, a reload counter and online state
const storage = new Map();
let storageWorks = true;
let reloads = 0;
let online = true;

globalThis.window = {
  sessionStorage: {
    getItem: (key) => {
      if (!storageWorks) throw new Error('storage blocked');
      return storage.has(key) ? storage.get(key) : null;
    },
    setItem: (key, value) => {
      if (!storageWorks) throw new Error('storage blocked');
      storage.set(key, String(value));
    }
  },
  location: { reload: () => { reloads += 1; } }
};
Object.defineProperty(globalThis, 'navigator', { value: { get onLine() { return online; } }, configurable: true });

const { isChunkLoadError, reloadForNewVersion, loadOrReload } = await import('../src/lib/chunkReload.js');

let n = 0;
const t = async (name, fn) => { await fn(); n++; console.log('PASS', name); };
const fresh = () => { storage.clear(); storageWorks = true; reloads = 0; online = true; };
const settledWithin = (promise, ms) => Promise.race([
  promise.then(() => 'resolved', () => 'rejected'),
  new Promise((resolve) => setTimeout(() => resolve('pending'), ms))
]);

await t('recognises each browser\'s "screen failed to download" message', () => {
  for (const message of [
    'Failed to fetch dynamically imported module: https://koodam-app.vercel.app/assets/PaymentScreen-abc123.js',
    'error loading dynamically imported module: https://koodam-app.vercel.app/assets/x.js',
    'Importing a module script failed.',
    'Failed to load module script: Expected a JavaScript module script but the server responded with a MIME type of "text/html".',
    'Unable to preload CSS for /assets/PaymentScreen-abc123.css',
    'ChunkLoadError: Loading chunk 42 failed.'
  ]) {
    assert.equal(isChunkLoadError(new Error(message)), true, message);
  }
});

await t('ordinary errors are not mistaken for one', () => {
  for (const message of ['Failed to fetch', 'Cannot read properties of undefined (reading \'map\')', '', undefined]) {
    assert.equal(isChunkLoadError(message === undefined ? undefined : new Error(message)), false, String(message));
  }
});

await t('reloads once, then not again within a minute (no reload loop)', () => {
  fresh();
  assert.equal(reloadForNewVersion(), true);
  assert.equal(reloadForNewVersion(), false);
  assert.equal(reloads, 1);
});

await t('reloads again once the minute has passed', () => {
  fresh();
  storage.set('gigezee-chunk-reload-at', String(Date.now() - 61 * 1000));
  assert.equal(reloadForNewVersion(), true);
  assert.equal(reloads, 1);
});

await t('doesn\'t reload while offline (it would only show the browser\'s error page)', () => {
  fresh();
  online = false;
  assert.equal(reloadForNewVersion(), false);
  assert.equal(reloads, 0);
});

await t('doesn\'t reload without storage, where a loop couldn\'t be stopped', () => {
  fresh();
  storageWorks = false;
  assert.equal(reloadForNewVersion(), false);
  assert.equal(reloads, 0);
});

await t('a screen that downloads is passed through untouched', async () => {
  fresh();
  const module = { PaymentScreen: () => null };
  assert.equal(await loadOrReload(async () => module)(), module);
  assert.equal(reloads, 0);
});

await t('a screen from an old release reloads the page and keeps loading', async () => {
  fresh();
  const load = loadOrReload(() => Promise.reject(new TypeError('Failed to fetch dynamically imported module: /assets/old.js')));
  assert.equal(await settledWithin(load(), 50), 'pending');
  assert.equal(reloads, 1);
});

await t('if the reload didn\'t help, the error reaches the error screen', async () => {
  fresh();
  storage.set('gigezee-chunk-reload-at', String(Date.now()));
  const load = loadOrReload(() => Promise.reject(new TypeError('Failed to fetch dynamically imported module: /assets/old.js')));
  await assert.rejects(load(), /dynamically imported module/);
  assert.equal(reloads, 0);
});

await t('any other loading error is not swallowed', async () => {
  fresh();
  await assert.rejects(loadOrReload(() => Promise.reject(new Error('boom')))(), /boom/);
  assert.equal(reloads, 0);
});

console.log(`\n${n} checks passed`);
