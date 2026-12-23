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

// Where the device is, as a place name. Resolves to '' when the person
// refuses the permission or the lookup fails — the caller decides what
// to say about it.
export const detectPlaceName = () =>
  new Promise((resolve) => {
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      resolve(null);
      return;
    }

    navigator.geolocation.getCurrentPosition(
      async (position) => {
        const { latitude, longitude } = position.coords;

        try {
          resolve({
            label: await reverseGeocode({ lat: latitude, lng: longitude }),
            coords: { lat: latitude, lng: longitude }
          });
        } catch (error) {
          console.error('Location lookup failed:', error);
          resolve({ label: '', coords: { lat: latitude, lng: longitude } });
        }
      },
      (error) => {
        console.warn('Could not read location:', error?.message);
        resolve(null);
      },
      { timeout: 10000 }
    );
  });
