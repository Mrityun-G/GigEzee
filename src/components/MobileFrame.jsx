import React from 'react';

// overlay renders over the whole phone screen (e.g. the chat), so it
// stays inside the frame instead of covering the browser window.
//
// On phones and tablets the app fills the screen exactly: the shell is the
// visible height (app-viewport, 100dvh), and the page itself never scrolls,
// only the screen inside it. A taller shell (100vh is the height with the
// browser's address bar hidden) let the page shift under the address bar
// and showed a dark strip over the bottom of the app.
//
// On a desktop browser (the frame: breakpoint) the app is drawn inside a
// phone frame instead, with a fake home bar.
export const MobileFrame = ({ children, overlay = null }) => {
  return (
    <div className="app-viewport w-full overflow-hidden bg-[#f8f9ff] frame:bg-slate-950 text-slate-100 flex flex-col items-center frame:py-6 frame:px-4 font-sans selection:bg-primary-container selection:text-white">
      {/* Main Container */}
      <div className="w-full flex-1 min-h-0 frame:flex-none frame:max-w-[430px] flex justify-center">
        {/* Device Frame */}
        {/* id: pop-ups portal here so they cover the phone screen only */}
        <div id="phone-screen" className="w-full h-full frame:h-[min(920px,calc(100dvh-3rem))] bg-[#f8f9ff] text-[#0b1c30] relative overflow-hidden frame:rounded-[48px] frame:shadow-[0_25px_60px_-15px_rgba(0,0,0,0.8),0_0_0_12px_#1e293b,0_0_0_14px_#334155] frame:border-4 frame:border-[#0f172a] pt-safe pb-safe px-safe frame:p-0 flex flex-col">
          {/* Screen Content Container with Smooth Scroll */}
          {/* data-scroll-root: the header watches this to hide on scroll */}
          <div data-scroll-root className="flex-1 min-h-0 w-full overflow-y-auto overflow-x-hidden flex flex-col relative bg-[#f8f9ff] overscroll-contain">
            {children}
          </div>

          {overlay}

          {/* Phone Bottom Home Bar */}
          <div className="hidden frame:flex w-full h-5 bg-[#f8f9ff] items-center justify-center shrink-0 z-50 pointer-events-none">
            <div className="w-32 h-1 bg-slate-900/30 rounded-full"></div>
          </div>
        </div>
      </div>
    </div>
  );
};
