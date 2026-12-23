// Address search and place names. Google when it is set up, otherwise (or
// when Google refuses a request) OpenStreetMap's Nominatim.
import { loadGoogleMaps } from './googleMaps.js';

const NOMINATIM = 'https://nominatim.openstreetmap.org';

const nominatim = async (path) => {
  const response = await fetch(`${NOMINATIM}${path}`, {
    headers: { Accept: 'application/json', 'Accept-Language': 'en' }
  });

  if (!response.ok) throw new Error(`Place lookup failed: ${response.status}`);

  return response.json();
};

// Runs `lookup` with Google Maps. undefined means "ask OpenStreetMap".
const withGoogle = async (lookup) => {
  const maps = await loadGoogleMaps();
  if (!maps) return undefined;

  try {
    return await lookup(maps);
  } catch (error) {
    console.warn('Google place lookup failed:', error?.message);
    return undefined;
  }
};

const googleGeocode = async (maps, request) => {
  const { Geocoder } = await maps.importLibrary('geocoding');

  try {
    return (await new Geocoder().geocode(request)).results;
  } catch (error) {
    if (error?.code === 'ZERO_RESULTS') return [];
    throw error;
  }
};

// Area name from OpenStreetMap, e.g. "Sholinganallur, Chennai"
export const describePlace = (address = {}) => {
  const area =
    address.neighbourhood ||
    address.suburb ||
    address.residential ||
    address.city_district ||
    address.quarter;

  const city =
    address.city ||
    address.town ||
    address.village ||
    address.municipality ||
    address.county;

  return [area, city].filter(Boolean).join(', ');
};

// The same from Google's address parts
export const describeGooglePlace = (components = []) => {
  const named = (...types) => {
    for (const type of types) {
      const part = components.find((component) => component.types.includes(type));
      if (part) return part.long_name;
    }
    return '';
  };

  const area = named('sublocality_level_1', 'sublocality', 'neighborhood');
  const city = named('locality', 'administrative_area_level_3', 'administrative_area_level_2');

  return [...new Set([area, city])].filter(Boolean).join(', ');
};

// Google answers a half-understood address with the middle of the city or
// state. A partner can't be sent there, so that counts as not found.
export const isUsableMatch = (result) => {
  const covers = (...types) => types.some((type) => result.types.includes(type));

  if (covers('country', 'administrative_area_level_1', 'administrative_area_level_2')) return false;

  return !(result.partial_match && covers('locality', 'administrative_area_level_3'));
};

/** Area name for a point; '' when it has none. Throws if the lookup fails. */
export const reverseGeocode = async ({ lat, lng }) => {
  const label = await withGoogle(async (maps) => {
    const [place] = await googleGeocode(maps, { location: { lat, lng } });
    return describeGooglePlace(place?.address_components);
  });

  if (label !== undefined) return label;

  const place = await nominatim(`/reverse?format=jsonv2&lat=${lat}&lon=${lng}`);
  return describePlace(place.address) || '';
};

/**
 * Finds a typed address, preferring matches near `near`.
 * Resolves to { lat, lng, address }, or null when it can't be found. Google
 * guesses at a mistyped address, so show `address` to whoever typed it.
 */
export const geocodeAddress = async (address, near) => {
  const query = (address || '').trim();
  if (query.length < 3) return null;

  // ~50 km box around the member to rank local matches first
  const box = near && {
    west: near.lng - 0.5,
    east: near.lng + 0.5,
    south: near.lat - 0.5,
    north: near.lat + 0.5
  };

  const found = await withGoogle(async (maps) => {
    const results = await googleGeocode(maps, {
      address: query,
      componentRestrictions: { country: 'IN' },
      ...(box && { bounds: box })
    });
    const match = results.find(isUsableMatch);
    return match
      ? { ...match.geometry.location.toJSON(), address: match.formatted_address }
      : null;
  });

  if (found !== undefined) return found;

  try {
    const viewbox = box ? `&viewbox=${box.west},${box.north},${box.east},${box.south}` : '';
    const [place] = await nominatim(
      `/search?format=jsonv2&limit=1&countrycodes=in${viewbox}&q=${encodeURIComponent(query)}`
    );
    return place
      ? { lat: Number(place.lat), lng: Number(place.lon), address: place.display_name }
      : null;
  } catch (error) {
    console.warn('Address lookup failed:', error?.message);
    return null;
  }
};

/**
 * Areas matching a search, as [{ id, label, locate }]. `locate()` resolves
 * to { lat, lng }: Google charges for a place's position only when it is
 * asked for, so that waits until one is picked.
 */
export const searchPlaces = async (query, near) => {
  const found = await withGoogle(async (maps) => {
    const { AutocompleteSuggestion, AutocompleteSessionToken } =
      await maps.importLibrary('places');

    const { suggestions } = await AutocompleteSuggestion.fetchAutocompleteSuggestions({
      input: query,
      includedRegionCodes: ['in'],
      sessionToken: new AutocompleteSessionToken(),
      ...(near && { locationBias: { center: near, radius: 50000 } })
    });

    return suggestions
      .map((suggestion) => suggestion.placePrediction)
      .filter(Boolean)
      .map((prediction) => ({
        id: prediction.placeId,
        // "Velachery" + "Chennai, Tamil Nadu, India" -> "Velachery, Chennai"
        label: [
          prediction.mainText?.text || prediction.text.text,
          prediction.secondaryText?.text.split(',')[0]
        ].filter(Boolean).join(', '),
        locate: async () => {
          const place = prediction.toPlace();
          await place.fetchFields({ fields: ['location'] });
          return place.location.toJSON();
        }
      }));
  });

  if (found !== undefined) return found;

  const places = await nominatim(
    `/search?format=jsonv2&addressdetails=1&limit=5&countrycodes=in&q=${encodeURIComponent(query)}`
  );

  return places.map((place) => ({
    id: place.place_id,
    label: describePlace(place.address) || place.display_name,
    locate: async () => ({ lat: Number(place.lat), lng: Number(place.lon) })
  }));
};
