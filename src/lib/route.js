// Road routes between two points, for the live maps. Google's when Google
// Maps is set up, otherwise OSRM, which needs no API key. OSRM's public demo
// server is for light use only; set VITE_OSRM_URL to your own OSRM server
// before heavy traffic.
import { useEffect, useRef, useState } from 'react';
import { haversineDistanceKm } from './geo.js';
import { loadGoogleMaps } from './googleMaps.js';

const OSRM_URL =
  import.meta.env?.VITE_OSRM_URL || 'https://router.project-osrm.org';

// Re-fetch at most this often while the partner moves
const MIN_REFETCH_MS = 15000;

// Further than this from the route means the partner took another road
const OFF_ROUTE_KM = 0.15;

// Where a road passes close to itself, take the part they reach first
const SAME_PLACE_KM = 0.03;

const googleRoute = async (maps, from, to) => {
  const { Route } = await maps.importLibrary('routes');
  const { routes } = await Route.computeRoutes({
    origin: from,
    destination: to,
    travelMode: 'DRIVING',
    // Traffic-aware routes cost twice as much, and the ETA doesn't use them
    routingPreference: 'TRAFFIC_UNAWARE',
    fields: ['path']
  });

  return routes?.[0]?.path?.map(({ lat, lng }) => [lat, lng]) || null;
};

const osrmRoute = async (from, to, signal) => {
  const url =
    `${OSRM_URL}/route/v1/driving/` +
    `${from.lng},${from.lat};${to.lng},${to.lat}` +
    '?overview=full&geometries=geojson';

  const response = await fetch(url, { signal });

  if (!response.ok) return null;

  const data = await response.json();
  const route = data.routes?.[0];

  if (data.code !== 'Ok' || !route) return null;

  // GeoJSON is [lng, lat]; the maps want [lat, lng]
  return route.geometry.coordinates.map(([lng, lat]) => [lat, lng]);
};

const toPoint = ([lat, lng]) => ({ lat, lng });

const withDistance = (path) => ({
  path,
  distanceKm: path.slice(1).reduce(
    (total, point, i) => total + haversineDistanceKm(toPoint(path[i]), toPoint(point)),
    0
  )
});

/**
 * { path: [[lat, lng], ...], distanceKm } for driving from `from` to `to`,
 * or null if no route could be found.
 */
export const fetchRoute = async (from, to, signal) => {
  const maps = await loadGoogleMaps();

  // A Google map may not show another service's route, so there is no
  // falling back to OSRM here: the map draws a straight line instead
  const path = maps
    ? await googleRoute(maps, from, to)
    : await osrmRoute(from, to, signal);

  return path?.length > 1 ? withDistance(path) : null;
};

// The closest point to `point` on the line from `a` to `b`. Flat-earth
// maths, which is exact enough over one stretch of road.
const closestOnSegment = (point, a, b) => {
  const squash = Math.cos((point.lat * Math.PI) / 180);
  const dx = (b[1] - a[1]) * squash;
  const dy = b[0] - a[0];
  const length = dx * dx + dy * dy;
  const along = length
    ? ((point.lng - a[1]) * squash * dx + (point.lat - a[0]) * dy) / length
    : 0;
  const t = Math.min(1, Math.max(0, along));

  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
};

/**
 * What is left of a route for someone now at `from`, or null once they have
 * left it. Saves asking for (and paying for) a new route at every move.
 */
export const remainingRoute = (path, from) => {
  const candidates = path.slice(1).map((end, i) => {
    const closest = closestOnSegment(from, path[i], end);
    return { i, closest, awayKm: haversineDistanceKm(from, toPoint(closest)) };
  });

  const nearestKm = Math.min(...candidates.map(({ awayKm }) => awayKm));

  if (!(nearestKm <= OFF_ROUTE_KM)) return null;

  const at = candidates.find(({ awayKm }) => awayKm <= nearestKm + SAME_PLACE_KM);

  return withDistance([at.closest, ...path.slice(at.i + 1)]);
};

// About 100 m: smaller moves don't change the route enough to matter
const roughKey = (point) =>
  point ? `${point.lat.toFixed(3)},${point.lng.toFixed(3)}` : '';

/**
 * The current road route from `from` to `to`, kept up to date as either
 * point moves. null while loading, without both points, or when routing
 * fails (callers fall back to a straight line).
 */
export const useRoute = (from, to) => {
  const [route, setRoute] = useState(null);
  const lastFetchRef = useRef(0);

  // The route on screen and the destination it leads to
  const currentRef = useRef(null);

  const toKey = roughKey(to);
  const key = from && to ? `${roughKey(from)}|${toKey}` : '';

  // Read inside the effect without re-running it on every GPS tick
  const pointsRef = useRef({ from, to });
  pointsRef.current = { from, to };

  useEffect(() => {
    const show = (next) => {
      currentRef.current = next && { path: next.path, toKey };
      setRoute(next);
    };

    if (!key) {
      show(null);
      return;
    }

    if (currentRef.current?.toKey === toKey) {
      const rest = remainingRoute(currentRef.current.path, pointsRef.current.from);

      if (rest) {
        show(rest);
        return;
      }
    }

    const controller = new AbortController();
    const wait = Math.max(
      0,
      lastFetchRef.current + MIN_REFETCH_MS - Date.now()
    );

    const timer = setTimeout(() => {
      lastFetchRef.current = Date.now();

      const { from: start, to: end } = pointsRef.current;

      fetchRoute(start, end, controller.signal)
        .then((next) => {
          // Google's lookup can't be cancelled, so a late answer is dropped
          if (!controller.signal.aborted) show(next);
        })
        .catch((error) => {
          if (controller.signal.aborted) return;
          console.warn('Route lookup failed:', error?.message);
          show(null);
        });
    }, wait);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [key]);

  return route;
};
