import React, { useEffect, useRef } from 'react';
import { GoogleMap, MapLine, MapMark, useGoogleMap } from './GoogleMap';

const ORANGE = '#ff6a00';

const boundsOf = (points) => {
  const bounds = new window.google.maps.LatLngBounds();
  points.forEach(({ lat, lng }) => bounds.extend({ lat, lng }));
  return bounds;
};

// Keeps the partner and the destination in view
const FrameView = ({ partner, destination }) => {
  const map = useGoogleMap();
  const framedRef = useRef(false);

  useEffect(() => {
    if (partner && destination) {
      // Refit the first time, and whenever the partner leaves the view
      if (!framedRef.current || !map.getBounds()?.contains(partner)) {
        map.fitBounds(boundsOf([partner, destination]), 36);
        framedRef.current = true;
      }
    } else if (partner || destination) {
      const { lat, lng } = partner || destination;
      map.panTo({ lat, lng });
    }
  }, [map, partner?.lat, partner?.lng, destination?.lat, destination?.lng]);

  return null;
};

// Orange dot, with an arrow when the device reports which way it's heading
const PartnerDot = ({ heading }) => (
  <div className="relative w-[34px] h-[34px] pointer-events-none">
    <div
      className="absolute inset-0 rounded-full"
      style={{ background: 'rgba(255,106,0,.25)', animation: 'gigezee-pulse 1.6s ease-out infinite' }}
    />
    {heading != null && (
      <div className="absolute inset-0" style={{ transform: `rotate(${heading}deg)` }}>
        <div
          className="absolute left-1/2 -top-0.5 -ml-1.5"
          style={{
            borderLeft: '6px solid transparent',
            borderRight: '6px solid transparent',
            borderBottom: `9px solid ${ORANGE}`
          }}
        />
      </div>
    )}
    <div
      className="absolute left-2 top-2 w-[18px] h-[18px] rounded-full border-[3px] border-white"
      style={{ background: ORANGE, boxShadow: '0 1px 4px rgba(0,0,0,.4)' }}
    />
  </div>
);

const DestinationPin = () => (
  <div
    className="w-7 h-7 rounded-full bg-[#0b1c30] border-[3px] border-white flex items-center justify-center pointer-events-none"
    style={{ boxShadow: '0 2px 6px rgba(0,0,0,.35)' }}
  >
    <span className="material-symbols-outlined text-white" style={{ fontSize: 16 }}>home</span>
  </div>
);

// A line of dashes, which Google draws as repeated symbols
const DASHED = {
  strokeOpacity: 0,
  icons: [{
    icon: { path: 'M 0,-1 0,1', strokeColor: ORANGE, strokeOpacity: 0.8, scale: 3 },
    offset: '0',
    repeat: '14px'
  }]
};

/** The live job map on Google Maps. Props: see LiveMap. */
export default function GoogleLiveMap({
  partner, partnerLocation, destination, route, heading, interactive
}) {
  return (
    <GoogleMap
      center={partner || destination}
      zoom={15}
      options={{
        maxZoom: 18,
        gestureHandling: interactive ? 'greedy' : 'none',
        zoomControl: interactive,
        // The page scrolls, not the map, when a mouse wheel passes over it
        scrollwheel: false,
        keyboardShortcuts: interactive
      }}
    >
      {partner && destination && (route?.length ? (
        <MapLine key="road" path={route} options={{ strokeColor: ORANGE, strokeWeight: 5, strokeOpacity: 0.85 }} />
      ) : (
        <MapLine
          key="straight"
          path={[[partner.lat, partner.lng], [destination.lat, destination.lng]]}
          options={DASHED}
        />
      ))}

      {destination && <MapMark position={destination}><DestinationPin /></MapMark>}
      {partner && <MapMark position={partner} zIndex={10}><PartnerDot heading={heading} /></MapMark>}

      {/* Framed on real GPS fixes, not every animation frame */}
      <FrameView partner={partnerLocation} destination={destination} />
    </GoogleMap>
  );
}
