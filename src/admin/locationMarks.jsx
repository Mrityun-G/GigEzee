// What the Locations map shows, whichever map it is drawn on
import React from 'react';
import { useInspect } from './context';
import { bookingStatus, dateTime, emergencyStatus } from './format';

// Marks: online partners in the accent, offline ones in the de-emphasis grey,
// bookings in the second series colour and open emergencies in the
// critical status colour - each named in the legend, never colour alone
export const COLORS = {
  online: '#2a78d6',
  offline: '#898781',
  booking: '#eb6834',
  emergency: '#d03b3b'
};

export const CHENNAI = { lat: 13.0827, lng: 80.2707 };

/** The dots to draw, in drawing order. `radius` and `border` are in pixels. */
export const marksFor = (data, layers) => [
  ...(layers.bookings ? data.bookings : []).map((item) => ({
    kind: 'booking', item, color: COLORS.booking, radius: 4.5, border: 1.5, opacity: 0.9
  })),
  ...(layers.partners ? data.partners : []).map((item) => ({
    kind: 'partner', item, color: item.present ? COLORS.online : COLORS.offline, radius: 7, border: 2, opacity: 1
  })),
  ...(layers.emergencies ? data.emergencies : []).map((item) => ({
    kind: 'emergency', item, color: COLORS.emergency, radius: 9, border: 2, opacity: 1
  }))
].map((mark) => ({ ...mark, key: `${mark.kind}-${mark.item.id}` }));

export const markTitle = ({ kind, item }) =>
  ({ booking: item.service, partner: item.name, emergency: `${item.service_type} emergency` })[kind];

const DETAILS = {
  booking: (item) => <p>{`${bookingStatus(item.status).label} · ${dateTime(item.created_at)}`}</p>,
  partner: (item) => (
    <>
      <p>{`${item.present ? 'Online' : 'Offline'} · travels ${item.radius_km} km${item.active ? '' : ' · cannot take jobs'}`}</p>
      <p className="text-xs">{item.skills.join(', ') || 'No services listed'}</p>
    </>
  ),
  emergency: (item) => <p>{emergencyStatus(item.status).label}</p>
};

const OPEN_LABEL = { booking: 'Open booking', partner: 'Open partner', emergency: 'Open' };

/** The bubble shown when a dot is clicked */
export const MarkDetails = ({ mark }) => {
  const inspect = useInspect();

  return (
    <>
      <p className="font-semibold">{markTitle(mark)}</p>
      {DETAILS[mark.kind](mark.item)}
      <button type="button" className="text-[#1c5cab] font-semibold mt-1" onClick={() => inspect(mark.kind, mark.item.id)}>
        {OPEN_LABEL[mark.kind]}
      </button>
    </>
  );
};
