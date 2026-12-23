import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// Checks that the Android apps can ask for location, and that a refusal
// gives phone instructions there and browser ones on the website.
// Run with: npm test

globalThis.window = globalThis;

const { locationBlockedMessage } = await import('../src/lib/geo.js');
const { translateText } = await import('../src/lib/translations.js');

const t = (name, fn) => { fn(); console.log('PASS', name); };

t('both apps declare the location permissions Android asks about', () => {
  const manifest = readFileSync(
    new URL('../android/app/src/main/AndroidManifest.xml', import.meta.url), 'utf8'
  );

  for (const name of ['ACCESS_COARSE_LOCATION', 'ACCESS_FINE_LOCATION']) {
    assert.ok(manifest.includes(`<uses-permission android:name="android.permission.${name}" />`), name);
  }
});

t('the website keeps its own message', () => {
  assert.equal(locationBlockedMessage('Allow it in your browser.'), 'Allow it in your browser.');
});

t('the apps point to the phone settings, in every language', () => {
  globalThis.Capacitor = { isNativePlatform: () => true };
  const message = locationBlockedMessage('Allow it in your browser.');
  assert.match(message, /phone's Settings/);
  assert.doesNotMatch(message, /browser|Windows/);
  for (const language of ['ta', 'kn']) {
    assert.notEqual(translateText(message, language), message, language);
  }
});
