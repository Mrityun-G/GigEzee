import React, { useEffect } from 'react';
import { Circle, CircleMarker, MapContainer, Popup, TileLayer, useMap } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import { CHENNAI, COLORS, MarkDetails, marksFor } from './locationMarks';

const FitToPoints = ({ points }) => {
  const map = useMap();

  useEffect(() => {
    if (!points.length) return;

    if (points.length === 1) {
      map.setView(points[0], 13);
      return;
    }

    const lats = points.map((point) => point[0]);
    const lngs = points.map((point) => point[1]);
    map.fitBounds([[Math.min(...lats), Math.min(...lngs)], [Math.max(...lats), Math.max(...lngs)]], { padding: [30, 30], maxZoom: 14 });
    // Fit once per data set, not on every render
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [points.length]);

  return null;
};

/** The Locations map on OpenStreetMap, used until Google Maps is set up */
export default function LocationsOsmMap({ data, layers, points }) {
  return (
    <MapContainer center={CHENNAI} zoom={11} style={{ height: '100%', width: '100%' }} scrollWheelZoom>
      <TileLayer
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        maxZoom={19}
        // OpenStreetMap blocks tiles requested without the site's address
        referrerPolicy="strict-origin-when-cross-origin"
      />
      <FitToPoints points={points} />

      {layers.radius && layers.partners && data.partners.map((partner) => (
        <Circle
          key={`r-${partner.id}`}
          center={[partner.lat, partner.lng]}
          radius={partner.radius_km * 1000}
          pathOptions={{ color: COLORS.online, weight: 1, opacity: 0.5, fillColor: COLORS.online, fillOpacity: 0.05 }}
          interactive={false}
        />
      ))}

      {marksFor(data, layers).map((mark) => (
        <CircleMarker
          key={mark.key}
          center={[mark.item.lat, mark.item.lng]}
          radius={mark.radius}
          pathOptions={{ color: '#ffffff', weight: mark.border, fillColor: mark.color, fillOpacity: mark.opacity }}
        >
          <Popup><MarkDetails mark={mark} /></Popup>
        </CircleMarker>
      ))}
    </MapContainer>
  );
}
