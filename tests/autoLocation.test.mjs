import assert from 'node:assert/strict';
// Checks how the customer's location is read from their device: GPS first,
// then the network, and what is said when neither works.
// Run with: npm test

globalThis.window = globalThis;

const { detectPlace, locationProblemMessage, placeName } = await import('../src/lib/geo.js');
const { translateText } = await import('../src/lib/translations.js');

const t = async (name, fn) => { await fn(); console.log('PASS', name); };

const HOME = { latitude: 12.9, longitude: 80.22 };
let asked = [];

// Each answer is { accuracy } for a fix or { code } for an error
const deviceAnswers = (...answers) => {
  asked = [];
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: {
      geolocation: {
        getCurrentPosition: (ok, fail, options) => {
          asked.push(options.enableHighAccuracy);
          const answer = answers.shift();
          if (answer.code) fail({ ...answer, message: 'test' });
          else ok({ coords: { ...HOME, ...answer } });
        }
      }
    }
  });
};

globalThis.fetch = async () => ({
  ok: true, json: async () => ({ address: { suburb: 'Sholinganallur', city: 'Chennai' } })
});

await t('GPS gives the position and the area name', async () => {
  deviceAnswers({ accuracy: 12 });
  assert.deepEqual(await detectPlace(), {
    coords: { lat: 12.9, lng: 80.22 }, label: 'Sholinganallur, Chennai', approximate: false
  });
  assert.deepEqual(asked, [true]);
});

await t('no GPS indoors: the network position is used', async () => {
  deviceAnswers({ code: 3 }, { accuracy: 2000 });
  const place = await detectPlace();
  assert.equal(place.approximate, true);
  assert.deepEqual(asked, [true, false]);
});

await t('a refusal is not asked again', async () => {
  deviceAnswers({ code: 1 });
  assert.deepEqual(await detectPlace(), { problem: 'blocked' });
  assert.equal(asked.length, 1);
});

await t('location switched off', async () => {
  deviceAnswers({ code: 2 }, { code: 2 });
  assert.deepEqual(await detectPlace(), { problem: 'unavailable' });
});

await t('the position is kept when its name cannot be found', async () => {
  globalThis.fetch = async () => ({ ok: false, status: 500 });
  deviceAnswers({ accuracy: 12 });
  const place = await detectPlace();
  assert.deepEqual([place.label, place.coords.lat], ['', 12.9]);
});

await t('what is shown for each state, in every language', () => {
  const shown = [
    placeName({ location: '', userCoords: null, locationStatus: 'finding' }),
    placeName({ location: '', userCoords: null, locationStatus: 'blocked' }),
    placeName({ location: '', userCoords: { lat: 1, lng: 1 }, locationStatus: 'found' }),
    locationProblemMessage('blocked'),
    locationProblemMessage('unavailable')
  ];
  assert.equal(new Set(shown).size, shown.length);
  for (const text of shown) {
    for (const language of ['ta', 'kn']) assert.ok(translateText(text, language), `${language}: ${text}`);
  }
  assert.equal(placeName({ location: 'Adyar', userCoords: null, locationStatus: 'picked' }), 'Adyar');
});
