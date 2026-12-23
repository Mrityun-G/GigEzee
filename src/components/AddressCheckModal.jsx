import React, { useEffect, useRef } from 'react';
import { useApp } from '../context/AppContext';
import { LiveMap } from './LiveMap';

// Asks "Is this the right place?" before a booking for someone else is sent
export const AddressCheckModal = () => {
  const { addressCheck } = useApp();

  return addressCheck ? <AddressCheck {...addressCheck} /> : null;
};

const AddressCheck = ({ typed, place, answer }) => {
  const { currentScreen } = useApp();
  const screenRef = useRef(currentScreen);
  const changeRef = useRef(null);

  useEffect(() => {
    changeRef.current?.focus();

    const onKey = (event) => {
      if (event.key === 'Escape') answer(false);
    };

    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [answer]);

  // Leaving the booking screen, e.g. with the phone's back button, is a no
  useEffect(() => {
    if (currentScreen !== screenRef.current) answer(false);
  }, [currentScreen, answer]);

  return (
    <div className="fixed inset-0 z-[9998] bg-black/60 flex items-end sm:items-center justify-center sm:p-4 animate-in fade-in duration-200">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="address-check-title"
        className="w-full max-w-md max-h-[90dvh] overflow-y-auto bg-white rounded-t-[32px] sm:rounded-[32px] shadow-2xl p-5 pb-safe flex flex-col gap-4"
      >
        <h3 id="address-check-title" className="text-lg font-extrabold text-[#0b1c30]">
          Is this the right place?
        </h3>

        <div className="relative h-48 shrink-0 rounded-2xl overflow-hidden border border-slate-200">
          <LiveMap destination={place} />
        </div>

        <dl className="flex flex-col gap-3 text-sm">
          <div>
            <dt className="text-xs text-slate-500">We found</dt>
            <dd translate="no" data-no-translate className="font-bold text-[#0b1c30] break-words">{place.address}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">You typed</dt>
            <dd translate="no" data-no-translate className="text-[#0b1c30] break-words">{typed}</dd>
          </div>
        </dl>

        <div className="flex gap-3 pb-3">
          <button
            ref={changeRef}
            type="button"
            onClick={() => answer(false)}
            className="flex-1 py-3 px-4 rounded-full border border-slate-300 text-sm font-bold text-[#0b1c30] active:scale-98 transition-all"
          >
            Change address
          </button>
          <button
            type="button"
            onClick={() => answer(true)}
            className="flex-1 py-3 px-4 rounded-full bg-[#ff6a00] hover:bg-[#a14000] text-sm font-bold text-white active:scale-98 transition-all"
          >
            Yes, send request
          </button>
        </div>
      </div>
    </div>
  );
};
