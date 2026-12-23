import assert from 'node:assert/strict';
// Checks "Continue with Google" in the Android apps against a stand-in for
// Android's account chooser (src/lib/nativeGoogle.js). Run with: npm test

let native = true;
let answer = null;
const calls = [];

globalThis.window = globalThis;
globalThis.Capacitor = {};
globalThis.androidBridge = {}; // how Capacitor knows it is on Android
await import('@capacitor/core');
globalThis.Capacitor.isNativePlatform = () => native;
globalThis.Capacitor.getPlatform = () => 'android';
globalThis.Capacitor.PluginHeaders = [{
  name: 'FirebaseAuthentication',
  methods: ['signInWithGoogle', 'signOut'].map((name) => ({ name, rtype: 'promise' }))
}];
globalThis.Capacitor.nativePromise = async (_plugin, method, options) => {
  calls.push({ method, options });
  if (answer instanceof Error) throw answer;
  return answer;
};

const { chooseGoogleAccount, forgetGoogleAccount } = await import('../src/lib/nativeGoogle.js');

const t = async (name, fn) => { calls.length = 0; await fn(); console.log('PASS', name); };
const failsWith = async (message, code) => {
  answer = new Error(message);
  await assert.rejects(chooseGoogleAccount(), (err) => err.code === code && err.message === message);
};

await t('the chosen account comes back as an ID token, with no second native login', async () => {
  answer = { user: null, credential: { providerId: 'google.com', idToken: 'token-1' } };
  assert.equal(await chooseGoogleAccount(), 'token-1');
  assert.deepEqual(calls, [{ method: 'signInWithGoogle', options: { skipNativeAuth: true } }]);
});

await t('closing the chooser counts as cancelling', async () => {
  await failsWith('activity is cancelled by the user.', 'auth/user-cancelled');
  await failsWith('[16] Cancelled by user.', 'auth/user-cancelled');
});

await t('a missing fingerprint is not mistaken for cancelling', async () => {
  await failsWith('[28444] Developer console is not set up correctly.', 'google/not-set-up');
  await failsWith('[16] Account reauth failed.', 'google/not-set-up');
});

await t('a phone with no Google account, or no internet, says so', async () => {
  await failsWith('No credentials available', 'google/no-account');
  await failsWith('7: network error', 'auth/network-request-failed');
});

await t('an answer without a token is an error', async () => {
  answer = { user: null, credential: null };
  await assert.rejects(chooseGoogleAccount(), /no ID token/);
});

await t('logout forgets the account in the app, never fails, and skips the website', async () => {
  answer = undefined;
  await forgetGoogleAccount();
  assert.equal(calls[0].method, 'signOut');
  answer = new Error('broken');
  await forgetGoogleAccount();
  native = false;
  calls.length = 0;
  await forgetGoogleAccount();
  assert.deepEqual(calls, []);
});
