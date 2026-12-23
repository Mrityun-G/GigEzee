import { isAndroidApp } from './nativeGoogle.js';
import { reverseGeocode } from './places.js';

const EARTH_RADIUS_KM = 6371;

// Great-circle distance between two lat/lng points, in kilometers.
export const haversineDistanceKm = (a, b) => {
  if (!a || !b) return null;
  const toRad = (deg) => (deg * Math.PI) / 180;
  const dLat = toRad(b.lat - a.lat);
  const dLng = toRad(b.lng - a.lng);
  const lat1 = toRad(a.lat);
  const lat2 = toRad(b.lat);

  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLng / 2) ** 2;
  return EARTH_RADIUS_KM * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
};

// Rough ETA assuming average city-traffic speed of 22 km/h.
export const estimateEtaMinutes = (distanceKm, avgSpeedKmh = 22) => {
  if (distanceKm == null) return null;
  return Math.max(1, Math.round((distanceKm / avgSpeedKmh) * 60));
};

// What to say when location is refused. The Android apps have no browser
// setting to change, and once Android stops asking, the phone's Settings
// is the only place left to allow it.
export const locationBlockedMessage = (onWebsite) =>
  isAndroidApp()
    ? "Location is blocked. In your phone's Settings, open Apps, choose this app, tap Permissions and allow Location. Then try again."
    : onWebsite;

// Why there is no location, and what the customer can do about it
export const locationProblemMessage = (status) =>
  status === 'blocked'
    ? locationBlockedMessage('Allow location access for this site, then try again.')
    : 'Your location is unavailable right now. Check that device location is turned on.';

// What to show for the customer's place; an area can have no name
export const placeName = ({ location, userCoords, locationStatus }) => {
  if (location) return location;
  if (userCoords) return 'Current location';
  return locationStatus === 'finding' ? 'Detecting location...' : 'Location not found';
};

// One reading of the device's position: { coords, accuracy } or { problem }
const readPosition = (options) =>
  new Promise((resolve) => {
    navigator.geolocation.getCurrentPosition(
      ({ coords }) =>
        resolve({
          coords: { lat: coords.latitude, lng: coords.longitude },
          accuracy: coords.accuracy
        }),
      (error) => {
        console.warn('Could not read location:', error?.message);
        resolve({ problem: error?.code === 1 ? 'blocked' : 'unavailable' });
      },
      options
    );
  });

// A fix wider than this could be the next street or further, e.g. a laptop,
// or a phone that only shares its approximate location
const APPROXIMATE_METRES = 500;

/**
 * Where the device is: { coords, label, approximate }. `label` is '' when
 * the area has no name or the lookup fails. When it can't be read, resolves
 * to { problem }: 'blocked' (permission refused) or 'unavailable'.
 */
export const detectPlace = async () => {
  if (typeof navigator === 'undefined' || !navigator.geolocation) {
    return { problem: 'unavailable' };
  }

  // GPS first, as a partner travels to this point. Indoors that often
  // never answers, so fall back to the Wi-Fi/network position.
  let fix = await readPosition({ enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 });

  if (fix.problem === 'unavailable') {
    fix = await readPosition({ enableHighAccuracy: false, timeout: 8000, maximumAge: 300000 });
  }

  if (fix.problem) return fix;

  let label = '';

  try {
    label = await reverseGeocode(fix.coords);
  } catch (error) {
    console.error('Location lookup failed:', error);
  }

  return { coords: fix.coords, label, approximate: fix.accuracy > APPROXIMATE_METRES };
};
