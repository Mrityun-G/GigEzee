import React, { useEffect, useState } from 'react';
import { useApp } from '../context/AppContext';
import { locationProblemMessage, placeName } from '../lib/geo';
import { LocationPicker } from './LocationPicker';

const NOTES = {
  finding: 'This takes a few seconds.',
  found: 'Found automatically. The partner comes here.',
  approximate: 'This may be a few streets off. Tap Change if it is wrong.',
  picked: 'You chose this area. The partner comes here.'
};

// Where the partner comes when customers book for themselves: read from
// their device, so there is nothing to type
export const BookingPlace = () => {
  const { location, userCoords, locationStatus, detectLocation } = useApp();
  const [picking, setPicking] = useState(false);

  // Checked again for each booking, in case they have moved since Home
  useEffect(() => {
    if (locationStatus !== 'picked') detectLocation();
  }, []);

  const missing = !userCoords && locationStatus !== 'finding';

  return (
    <div
      className={`flex items-start gap-2 p-2.5 rounded-xl text-[#0b1c30] ${
        missing ? 'bg-[#ffdbcc]' : 'bg-[#eff4ff]'
      }`}
    >
      <span className="material-symbols-outlined text-[#a14000] text-[18px] shrink-0">
        {missing ? 'info' : 'my_location'}
      </span>

      <div className="flex-1 min-w-0">
        <p className="text-xs font-bold break-words">
          {placeName({ location, userCoords, locationStatus })}
        </p>
        <p className="text-[11px] leading-relaxed text-[#5a4136]">
          {missing ? locationProblemMessage(locationStatus) : NOTES[locationStatus]}
        </p>
      </div>

      {locationStatus !== 'finding' && (
        <button
          type="button"
          onClick={() => setPicking(true)}
          className="shrink-0 px-2 py-1 text-xs font-bold text-[#a14000]"
        >
          {missing ? 'Set location' : 'Change'}
        </button>
      )}

      {picking && <LocationPicker onClose={() => setPicking(false)} />}
    </div>
  );
};
