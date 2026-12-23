import assert from 'node:assert/strict';
// Checks map routes and address search. There is no Google key here, so
// lookups must use OpenStreetMap, as they do until a key is set up.
// Run with: npm test
import { fetchRoute, remainingRoute } from '../src/lib/route.js';
import {
  describeGooglePlace, geocodeAddress, isUsableMatch, reverseGeocode, searchPlaces
} from '../src/lib/places.js';

const t = async (name, fn) => { await fn(); console.log('PASS', name); };

const asked = [];
const answerWith = (body) => {
  asked.length = 0;
  globalThis.fetch = async (url) => {
    asked.push(url);
    return { ok: true, json: async () => body };
  };
};

// North along one road, then east. 0.01 degrees is about 1.1 km.
const path = [[13.00, 80.20], [13.01, 80.20], [13.02, 80.20], [13.02, 80.21]];

await t('a partner on the route keeps it, minus the part already driven', () => {
  const rest = remainingRoute(path, { lat: 13.015, lng: 80.2002 });
  assert.equal(rest.path.length, 3);
  assert.ok(Math.abs(rest.path[0][0] - 13.015) < 1e-6);
  assert.deepEqual(rest.path.at(-1), [13.02, 80.21]);
  assert.ok(rest.distanceKm > 1.5 && rest.distanceKm < 1.8, String(rest.distanceKm));
});

await t('a partner who takes another road needs a new route', () => {
  assert.equal(remainingRoute(path, { lat: 13.01, lng: 80.205 }), null);
});

await t('a U-turn does not skip the partner ahead to the return side', () => {
  // Up one side of a divided road and back down the other, 15 m apart
  const uTurn = [[13.00, 80.20], [13.02, 80.20], [13.02, 80.20014], [13.00, 80.20014]];
  const rest = remainingRoute(uTurn, { lat: 13.005, lng: 80.2001 });
  assert.ok(rest.distanceKm > 3.5, String(rest.distanceKm));
});

await t('at the end of the route nothing is left to drive', () => {
  assert.ok(remainingRoute(path, { lat: 13.02, lng: 80.21 }).distanceKm < 0.05);
});

await t('without a key, routes come from OSRM', async () => {
  answerWith({ code: 'Ok', routes: [{ geometry: { coordinates: path.map(([lat, lng]) => [lng, lat]) } }] });
  const route = await fetchRoute({ lat: 13, lng: 80.2 }, { lat: 13.02, lng: 80.21 });
  assert.match(asked[0], /project-osrm/);
  assert.deepEqual(route.path, path);
  assert.ok(route.distanceKm > 3.2 && route.distanceKm < 3.4);
});

await t('without a key, address search uses OpenStreetMap', async () => {
  answerWith([{ place_id: 7, display_name: 'Velachery, Chennai, India', lat: '12.98', lon: '80.22', address: { suburb: 'Velachery', city: 'Chennai' } }]);
  assert.deepEqual(await geocodeAddress('Velachery', { lat: 13, lng: 80 }), {
    lat: 12.98, lng: 80.22, address: 'Velachery, Chennai, India'
  });

  const [place] = await searchPlaces('Velachery');
  assert.equal(place.label, 'Velachery, Chennai');
  assert.deepEqual(await place.locate(), { lat: 12.98, lng: 80.22 });

  answerWith({ address: { suburb: 'Velachery', city: 'Chennai' } });
  assert.equal(await reverseGeocode({ lat: 12.98, lng: 80.22 }), 'Velachery, Chennai');
  assert.match(asked[0], /nominatim/);
});

await t('Google address parts become an area and a city', () => {
  const part = (long_name, ...types) => ({ long_name, types });
  assert.equal(describeGooglePlace([
    part('4th Street', 'route'),
    part('Sholinganallur', 'political', 'sublocality', 'sublocality_level_1'),
    part('Chennai', 'locality', 'political')
  ]), 'Sholinganallur, Chennai');
  assert.equal(describeGooglePlace([part('Vellore', 'locality')]), 'Vellore');
  assert.equal(describeGooglePlace([]), '');
});

await t('a half-understood address is not sent to the middle of the city', () => {
  assert.equal(isUsableMatch({ types: ['locality'], partial_match: true }), false);
  assert.equal(isUsableMatch({ types: ['administrative_area_level_1'] }), false);
  assert.equal(isUsableMatch({ types: ['locality'] }), true);
  assert.equal(isUsableMatch({ types: ['street_address'], partial_match: true }), true);
});
