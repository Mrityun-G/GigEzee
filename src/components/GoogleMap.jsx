// Small React wrappers over Google Maps. Render them only once
// useGoogleMaps() says 'ready'.
import React, { createContext, useContext, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

const MapContext = createContext(null);
export const useGoogleMap = () => useContext(MapContext);

export const GoogleMap = ({ center, zoom, options, children }) => {
  const boxRef = useRef(null);
  const [map, setMap] = useState(null);

  // Google charges for each map created, so it is made once and then moved
  useEffect(() => {
    setMap(new window.google.maps.Map(boxRef.current, {
      center,
      zoom,
      streetViewControl: false,
      mapTypeControl: false,
      fullscreenControl: false,
      cameraControl: false,
      clickableIcons: false,
      ...options
    }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const optionsKey = JSON.stringify(options);

  useEffect(() => {
    map?.setOptions(JSON.parse(optionsKey));
  }, [map, optionsKey]);

  return (
    <>
      <div ref={boxRef} style={{ width: '100%', height: '100%' }} />
      {map && <MapContext.Provider value={map}>{children}</MapContext.Provider>}
    </>
  );
};

// Our own HTML, centred on a point of the map. Google's Marker is being
// retired and its replacement needs a map ID set up in the console.
export const MapMark = ({ position, zIndex = 0, children }) => {
  const map = useGoogleMap();
  const [box] = useState(() => {
    const element = document.createElement('div');
    element.style.cssText = 'position:absolute;transform:translate(-50%,-50%)';
    return element;
  });
  const positionRef = useRef(position);
  const overlayRef = useRef(null);

  positionRef.current = position;

  useEffect(() => {
    const { OverlayView, LatLng } = window.google.maps;
    const overlay = new OverlayView();

    overlay.onAdd = () => overlay.getPanes().overlayMouseTarget.append(box);
    overlay.onRemove = () => box.remove();
    overlay.draw = () => {
      const { lat, lng } = positionRef.current;
      const point = overlay.getProjection()?.fromLatLngToDivPixel(new LatLng(lat, lng));
      if (!point) return;
      box.style.left = `${point.x}px`;
      box.style.top = `${point.y}px`;
    };

    // Clicking a mark must not also click or drag the map under it
    OverlayView.preventMapHitsFrom(box);
    overlay.setMap(map);
    overlayRef.current = overlay;

    return () => overlay.setMap(null);
  }, [map, box]);

  useEffect(() => {
    if (overlayRef.current?.getProjection()) overlayRef.current.draw();
  }, [position.lat, position.lng]);

  useEffect(() => {
    box.style.zIndex = zIndex;
  }, [box, zIndex]);

  return createPortal(children, box);
};

const useShape = (create, options) => {
  const map = useGoogleMap();
  const [shape] = useState(create);
  const key = JSON.stringify(options);

  useEffect(() => {
    shape.setMap(map);
    return () => shape.setMap(null);
  }, [shape, map]);

  useEffect(() => {
    shape.setOptions(options);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape, key]);

  return null;
};

export const MapLine = ({ path, options }) =>
  useShape(() => new window.google.maps.Polyline(), {
    clickable: false,
    path: path.map(([lat, lng]) => ({ lat, lng })),
    ...options
  });

export const MapCircle = (options) =>
  useShape(() => new window.google.maps.Circle(), { clickable: false, ...options });
