import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { GoogleMap, MapCircle, MapMark, useGoogleMap } from '../components/GoogleMap';
import { CHENNAI, COLORS, MarkDetails, markTitle, marksFor } from './locationMarks';

const FitToPoints = ({ points }) => {
  const map = useGoogleMap();

  useEffect(() => {
    if (!points.length) return;

    const bounds = new window.google.maps.LatLngBounds();
    points.forEach(([lat, lng]) => bounds.extend({ lat, lng }));

    // Close together or alone, they would be shown at street level
    map.setOptions({ maxZoom: points.length === 1 ? 13 : 14 });
    map.fitBounds(bounds, 30);
    window.google.maps.event.addListenerOnce(map, 'idle', () => map.setOptions({ maxZoom: null }));
    // Fit once per data set, not on every render
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, points.length]);

  return null;
};

const Bubble = ({ mark, onClose }) => {
  const map = useGoogleMap();
  const [box] = useState(() => document.createElement('div'));

  useEffect(() => {
    const bubble = new window.google.maps.InfoWindow({
      content: box,
      position: { lat: mark.item.lat, lng: mark.item.lng },
      pixelOffset: new window.google.maps.Size(0, -mark.radius)
    });
    bubble.addListener('closeclick', onClose);
    bubble.open({ map });
    return () => bubble.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, box, mark.key]);

  return createPortal(<MarkDetails mark={mark} />, box);
};

/** The Locations map on Google Maps */
export default function LocationsGoogleMap({ data, layers, points }) {
  const [openKey, setOpenKey] = useState(null);
  const marks = marksFor(data, layers);
  const open = marks.find((mark) => mark.key === openKey);

  return (
    <GoogleMap center={CHENNAI} zoom={11} options={{ gestureHandling: 'greedy' }}>
      <FitToPoints points={points} />

      {layers.radius && layers.partners && data.partners.map((partner) => (
        <MapCircle
          key={`r-${partner.id}`}
          center={{ lat: partner.lat, lng: partner.lng }}
          radius={partner.radius_km * 1000}
          strokeColor={COLORS.online}
          strokeWeight={1}
          strokeOpacity={0.5}
          fillColor={COLORS.online}
          fillOpacity={0.05}
        />
      ))}

      {marks.map((mark, index) => (
        <MapMark key={mark.key} position={mark.item} zIndex={index}>
          <button
            type="button"
            aria-label={markTitle(mark)}
            onClick={() => setOpenKey(mark.key)}
            className="block rounded-full"
            style={{
              width: mark.radius * 2 + mark.border,
              height: mark.radius * 2 + mark.border,
              background: mark.color,
              border: `${mark.border}px solid #ffffff`,
              opacity: mark.opacity
            }}
          />
        </MapMark>
      ))}

      {open && <Bubble mark={open} onClose={() => setOpenKey(null)} />}
    </GoogleMap>
  );
}
