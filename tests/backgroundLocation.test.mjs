import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// Checks how the Android partner app starts, renews and ends live location
// sharing (src/lib/backgroundLocation.js) against a stand-in for
// LiveLocationService.java. Run with: npm test

let refuse = null;
let answerStart = null;
const calls = [];
const listeners = {};

globalThis.window = globalThis;
globalThis.Capacitor = {};
globalThis.androidBridge = {}; // how Capacitor knows it is on Android
await import('@capacitor/core');
globalThis.Capacitor.isNativePlatform = () => true;
globalThis.Capacitor.getPlatform = () => 'android';
globalThis.Capacitor.nativePromise = async (_plugin, method, options) => {
  calls.push([method, options?.token]);
  if (method !== 'start') return;
  if (refuse) throw Object.assign(new Error('refused'), { code: refuse });
  if (answerStart) await answerStart;
};
globalThis.Capacitor.nativeCallback = (_plugin, method, options, callback) => {
  if (method === 'addListener') listeners[options.eventName] = callback;
  return 'callback-id';
};

const { canShareInBackground, shareInBackground, stopLeftoverSharing } =
  await import('../src/lib/backgroundLocation.js');

const settle = () => new Promise((resolve) => setTimeout(resolve, 20));
const events = [];
const share = (options = {}) => shareInBackground({
  url: 'https://db/liveLocations/o1.json',
  getToken: async (fresh) => (fresh ? 'fresh' : 'saved'),
  notification: { title: 't', text: 'x', stopLabel: 's' },
  onError: (code) => events.push(`error ${code}`),
  onStopped: (reason) => events.push(`stopped ${reason}`),
  ...options
});

const t = async (name, fn) => {
  calls.length = 0;
  events.length = 0;
  refuse = null;
  answerStart = null;
  await fn();
  console.log('PASS', name);
};

await t('the website, and apps without the service, keep the browser GPS', async () => {
  assert.equal(canShareInBackground(), false);
  await stopLeftoverSharing();
  assert.deepEqual(calls, []);
});

globalThis.Capacitor.PluginHeaders = [{
  name: 'LiveLocation',
  methods: [
    ...['start', 'stop', 'setToken', 'removeListener'].map((name) => ({ name, rtype: 'promise' })),
    { name: 'addListener', rtype: 'callback' }
  ]
}];

await t('it starts with a fresh token and stops when told', async () => {
  assert.equal(canShareInBackground(), true);
  const stop = share();
  await settle();
  await stop();
  assert.deepEqual(calls.filter(([m]) => m !== 'removeListener'), [['start', 'fresh'], ['stop', undefined]]);
  assert.deepEqual(events, []);
});

await t('offline, it starts with the saved token', async () => {
  const stop = share({
    getToken: async (fresh) => { if (fresh) throw new Error('offline'); return 'saved'; }
  });
  await settle();
  assert.deepEqual(calls[0], ['start', 'saved']);
  await stop();
});

await t('an expired token is renewed once', async () => {
  const stop = share();
  await settle();
  listeners.tokenExpired({});
  listeners.tokenExpired({});
  await settle();
  assert.deepEqual(calls.filter(([m]) => m === 'setToken'), [['setToken', 'fresh']]);
  await stop();
});

await t('a refusal, or location switched off, is reported', async () => {
  refuse = 'BLOCKED';
  share();
  await settle();
  refuse = 'UNAVAILABLE';
  share();
  await settle();
  assert.deepEqual(events, ['error BLOCKED', 'error UNAVAILABLE']);
});

await t('Stop in the notification reaches the screen, once', async () => {
  share();
  await settle();
  const stopped = listeners.stopped;
  stopped({ reason: 'notification' });
  stopped({ reason: 'notification' });
  assert.deepEqual(events, ['stopped notification']);
});

await t('stopping one job never ends the next one', async () => {
  let started;
  answerStart = new Promise((resolve) => { started = resolve; });
  const stopFirst = share();
  await settle();
  stopFirst();
  const stopSecond = share();
  started();
  await settle();
  assert.deepEqual(calls.map(([m]) => m).filter((m) => m !== 'removeListener'), ['start', 'stop', 'start']);
  await stopSecond();
});

await t('the app declares what Android needs for it', async () => {
  const manifest = readFileSync(
    new URL('../android/app/src/main/AndroidManifest.xml', import.meta.url), 'utf8'
  );
  assert.match(manifest, /android:name="\.LiveLocationService"[^>]*foregroundServiceType="location"/);
  for (const name of ['FOREGROUND_SERVICE', 'FOREGROUND_SERVICE_LOCATION', 'POST_NOTIFICATIONS', 'WAKE_LOCK']) {
    assert.ok(manifest.includes(`"android.permission.${name}"`), name);
  }
});
