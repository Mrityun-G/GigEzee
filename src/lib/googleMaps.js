// Google Maps, used for every map and address search once
// VITE_GOOGLE_MAPS_API_KEY is set. Without a key, or when Google refuses
// it or can't be reached, callers use OpenStreetMap instead, so the maps
// never go blank. Setup: docs/GOOGLE-MAPS.md.
import { useEffect, useState } from 'react';

const KEY = import.meta.env?.VITE_GOOGLE_MAPS_API_KEY?.trim() || '';

const LOAD_TIMEOUT_MS = 10000;
const CALLBACK = '__gigezeeGoogleMapsReady';

// 'off' (use OpenStreetMap) | 'idle' | 'loading' | 'ready'
let status = KEY ? 'idle' : 'off';
let loading = null;
const listeners = new Set();

const setStatus = (next) => {
  status = next;
  listeners.forEach((listener) => listener(next));
};

/** Resolves to `google.maps`, or null when OpenStreetMap should be used. */
export const loadGoogleMaps = () => {
  if (status === 'off') return Promise.resolve(null);
  if (loading) return loading;

  setStatus('loading');

  loading = new Promise((resolve) => {
    const giveUp = (reason) => {
      if (status === 'off') return;
      console.warn(`Google Maps is unavailable (${reason}); using OpenStreetMap.`);
      setStatus('off');
      resolve(null);
    };

    const timer = setTimeout(() => giveUp('timed out'), LOAD_TIMEOUT_MS);

    // Google calls this when it refuses the key: wrong key, a website that
    // isn't on the key's list, or billing turned off. It can come after the
    // map is already on screen.
    window.gm_authFailure = () => giveUp('key refused');

    window[CALLBACK] = async () => {
      try {
        await window.google.maps.importLibrary('maps');
        clearTimeout(timer);
        // The time limit may already have passed
        if (status !== 'loading') return;
        setStatus('ready');
        resolve(window.google.maps);
      } catch (error) {
        clearTimeout(timer);
        giveUp(error?.message);
      }
    };

    const params = new URLSearchParams({
      key: KEY,
      v: 'quarterly',
      loading: 'async',
      callback: CALLBACK,
      language: 'en',
      region: 'IN',
      // Google is told which site is asking, never which page
      auth_referrer_policy: 'origin'
    });

    const script = document.createElement('script');
    script.src = `https://maps.googleapis.com/maps/api/js?${params}`;
    script.async = true;
    script.referrerPolicy = 'strict-origin-when-cross-origin';
    script.onerror = () => {
      clearTimeout(timer);
      giveUp('could not be downloaded');
    };
    document.head.append(script);
  });

  return loading;
};

/** 'loading' | 'ready' (draw Google's map) | 'off' (draw OpenStreetMap's) */
export const useGoogleMaps = () => {
  const [current, setCurrent] = useState(status);

  useEffect(() => {
    listeners.add(setCurrent);
    setCurrent(status);
    loadGoogleMaps();
    return () => listeners.delete(setCurrent);
  }, []);

  return current === 'idle' ? 'loading' : current;
};
