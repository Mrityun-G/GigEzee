import { useCallback, useEffect, useRef, useState } from 'react';
import { detectPlace } from './geo';

// Coming back to the app reads the location again, but not straight after
// the last attempt: Android's own permission prompt also leaves the app
// for a moment, and must not set off another one.
const RETRY_AFTER_MS = 10 * 1000;
const STALE_AFTER_MS = 5 * 60 * 1000;

/**
 * Where the customer is, read from the device so they never type it.
 *
 * locationStatus: 'finding', 'found' (from the device), 'approximate' (the
 * same, but could be some streets off), 'picked' (an area they searched
 * for), or 'blocked' / 'unavailable' when the device gave nothing.
 */
export const useCustomerLocation = (watching) => {
  // Area name; '' until found, or when the area has no name
  const [location, setLocation] = useState('');
  // { lat, lng }
  const [userCoords, setUserCoords] = useState(null);
  const [locationStatus, setLocationStatus] = useState('finding');

  // The latest place, for callers that waited for a detection to finish
  const placeRef = useRef(null);
  const statusRef = useRef('finding');
  const runningRef = useRef(null);
  const finishedAtRef = useRef(0);
  // Goes up when an area is picked, so a detection still running then
  // doesn't replace it
  const picksRef = useRef(0);

  const show = useCallback((place, status) => {
    placeRef.current = place;
    statusRef.current = status;
    setLocation(place?.label || '');
    setUserCoords(place?.coords || null);
    setLocationStatus(status);
  }, []);

  /** Reads the device's location. Resolves to { coords, label } or { problem }. */
  const detectLocation = useCallback(() => {
    if (runningRef.current) return runningRef.current;

    const picks = picksRef.current;

    // A place already on screen stays there while it is checked again
    if (!placeRef.current) {
      statusRef.current = 'finding';
      setLocationStatus('finding');
    }

    runningRef.current = detectPlace().then((found) => {
      runningRef.current = null;
      finishedAtRef.current = Date.now();

      if (picks !== picksRef.current) return placeRef.current;

      if (!found.problem) {
        show(found, found.approximate ? 'approximate' : 'found');
      } else if (!placeRef.current) {
        show(null, found.problem);
      }

      return found;
    });

    return runningRef.current;
  }, [show]);

  /** An area chosen from the search, kept until they ask for their own. */
  const pickLocation = useCallback((label, coords) => {
    picksRef.current += 1;
    show({ label, coords }, 'picked');
  }, [show]);

  /** Where a booking for the customer goes: { coords, label } or null. */
  const placeForBooking = useCallback(async () => {
    if (runningRef.current) await runningRef.current;
    else if (!placeRef.current) await detectLocation();

    return placeRef.current;
  }, [detectLocation]);

  // They may have travelled, or just allowed location in Settings
  useEffect(() => {
    if (!watching) return undefined;

    const onVisible = () => {
      if (document.visibilityState !== 'visible' || statusRef.current === 'picked') return;

      const wait = placeRef.current ? STALE_AFTER_MS : RETRY_AFTER_MS;
      if (Date.now() - finishedAtRef.current > wait) detectLocation();
    };

    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [watching, detectLocation]);

  return {
    location,
    setLocation,
    userCoords,
    locationStatus,
    detectLocation,
    pickLocation,
    placeForBooking
  };
};
