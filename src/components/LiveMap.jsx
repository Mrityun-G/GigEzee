import React, { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { useGoogleMaps } from '../lib/googleMaps';
import { loadOrReload } from '../lib/chunkReload';

// Only the map in use is downloaded
const GoogleLiveMap = lazy(loadOrReload(() => import('./GoogleLiveMap')));
const OsmLiveMap = lazy(loadOrReload(() => import('./OsmLiveMap')));

// Glides the marker to each new GPS fix instead of jumping
const useGlidingPosition = (target, durationMs = 1000) => {
  const [position, setPosition] = useState(target);
  const fromRef = useRef(target);

  useEffect(() => {
    if (!target) {
      setPosition(null);
      fromRef.current = null;
      return;
    }

    const from = fromRef.current;

    if (!from) {
      setPosition(target);
      fromRef.current = target;
      return;
    }

    let frame;
    const start = performance.now();

    const step = (now) => {
      const t = Math.min(1, (now - start) / durationMs);
      const next = {
        lat: from.lat + (target.lat - from.lat) * t,
        lng: from.lng + (target.lng - from.lng) * t
      };

      fromRef.current = next;
      setPosition(next);

      if (t < 1) frame = requestAnimationFrame(step);
    };

    frame = requestAnimationFrame(step);

    return () => cancelAnimationFrame(frame);
  }, [target?.lat, target?.lng]);

  return position;
};

/**
 * Live job map: the partner's GPS position moving towards the job, on
 * Google Maps when it is set up and OpenStreetMap otherwise.
 * `route` is a road path ([[lat, lng], ...]); without it a straight
 * dashed line is drawn. `interactive` allows panning and zooming.
 */
export const LiveMap = ({
  partnerLocation,
  destination,
  route,
  interactive = false
}) => {
  const provider = useGoogleMaps();

  const partner = useGlidingPosition(
    partnerLocation
      ? { lat: partnerLocation.lat, lng: partnerLocation.lng }
      : null
  );

  const heading = partnerLocation?.heading;
  const blank = <div className="absolute inset-0 bg-slate-100" />;

  // Nothing to show until either location is known
  if (provider === 'loading' || !(partner || destination)) return blank;

  const Map = provider === 'ready' ? GoogleLiveMap : OsmLiveMap;

  // z-0 keeps the map's own layers under overlays drawn on the map
  return (
    <div className="absolute inset-0 z-0">
      <Suspense fallback={blank}>
        <Map
          partner={partner}
          partnerLocation={partnerLocation}
          destination={destination}
          route={route}
          heading={heading == null ? null : Math.round(heading)}
          interactive={interactive}
        />
      </Suspense>
    </div>
  );
};
