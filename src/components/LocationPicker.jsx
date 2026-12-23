import React, { useState } from 'react';
import { useApp } from '../context/AppContext';
import { locationProblemMessage } from '../lib/geo';
import { searchPlaces } from '../lib/places';
import { useGoogleMaps } from '../lib/googleMaps';

// The way round automatic location: try the device again, or search for an
// area when it can't be read or is wrong.
export const LocationPicker = ({ onClose }) => {
  const {
    userCoords,
    locationStatus,
    detectLocation,
    pickLocation,
    showToast
  } = useApp();

  const [locating, setLocating] = useState(false);
  const [problem, setProblem] = useState('');

  const useDeviceLocation = async () => {
    setLocating(true);
    setProblem('');

    const place = await detectLocation();

    setLocating(false);

    if (place?.problem) {
      setProblem(place.problem);
      return;
    }

    if (place?.label) showToast(`Location set to ${place.label}`);
    onClose();
  };

  const shownProblem =
    problem ||
    (!locating && ['blocked', 'unavailable'].includes(locationStatus) ? locationStatus : '');

  // Search for an area by name
  const googleMaps = useGoogleMaps();
  const [placeQuery, setPlaceQuery] = useState('');
  const [placeResults, setPlaceResults] = useState([]);
  const [searchingPlaces, setSearchingPlaces] = useState(false);

  const submitPlaceSearch = async (event) => {
    event.preventDefault();
    const query = placeQuery.trim();
    if (query.length < 3) return;

    setSearchingPlaces(true);

    try {
      setPlaceResults(await searchPlaces(query, userCoords));
    } catch (error) {
      console.error('Place search failed:', error);
      showToast('Could not search places. Please try again.');
    } finally {
      setSearchingPlaces(false);
    }
  };

  const pickPlace = async (place) => {
    let coords;

    try {
      coords = await place.locate();
    } catch (error) {
      console.error('Place lookup failed:', error);
      showToast('Could not find that place. Please try again.');
      return;
    }

    pickLocation(place.label, coords);
    showToast(`Location set to ${place.label}`);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-xs flex items-center justify-center p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="location-picker-title"
        className="w-full max-w-sm bg-white rounded-3xl p-5 shadow-2xl border border-slate-100 animate-in zoom-in-95 duration-150"
      >
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <span className="material-symbols-outlined text-[#a14000]">
              location_on
            </span>

            <h3 id="location-picker-title" className="font-bold text-[#0b1c30] text-base">
              Your location
            </h3>
          </div>

          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="w-8 h-8 rounded-full bg-slate-100 flex items-center justify-center text-slate-500 hover:bg-slate-200"
          >
            <span className="material-symbols-outlined text-sm">
              close
            </span>
          </button>
        </div>

        <div className="flex flex-col gap-2">
          <button
            type="button"
            onClick={useDeviceLocation}
            disabled={locating}
            className="flex items-center gap-2 p-3 rounded-2xl text-left text-sm font-semibold bg-[#eff4ff] text-[#a14000] border-2 border-[#ff6a00] disabled:opacity-60"
          >
            <span className="material-symbols-outlined text-lg">my_location</span>
            <span>{locating ? 'Finding you…' : 'Use my current location'}</span>
          </button>

          {shownProblem && (
            <p role="alert" className="text-xs text-[#a14000] font-semibold leading-relaxed">
              {locationProblemMessage(shownProblem)}
            </p>
          )}

          <form onSubmit={submitPlaceSearch} className="flex gap-2">
            <input
              value={placeQuery}
              onChange={(event) => setPlaceQuery(event.target.value)}
              placeholder="Search area, e.g. Velachery"
              aria-label="Search area"
              className="flex-1 min-w-0 rounded-2xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40"
            />
            <button
              type="submit"
              disabled={searchingPlaces || placeQuery.trim().length < 3}
              className="px-4 rounded-2xl bg-[#ff6a00] text-white text-xs font-bold disabled:opacity-50"
            >
              {searchingPlaces ? '…' : 'Search'}
            </button>
          </form>

          {placeResults.map((place) => (
            <button
              key={place.id}
              type="button"
              onClick={() => pickPlace(place)}
              className="flex items-center gap-2 p-3 rounded-2xl text-left text-sm font-semibold bg-slate-50 hover:bg-slate-100 text-[#0b1c30]"
            >
              <span className="material-symbols-outlined text-slate-400 text-lg">location_on</span>
              <span className="truncate">{place.label}</span>
            </button>
          ))}

          {/* Google requires its name beside results shown without a map */}
          {googleMaps === 'ready' && (
            <p translate="no" className="text-[11px] text-slate-500 text-right">
              Google Maps
            </p>
          )}
        </div>
      </div>
    </div>
  );
};
