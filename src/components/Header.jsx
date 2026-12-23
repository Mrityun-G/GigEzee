
import React, { useState, useEffect, useRef } from 'react';
import { useApp } from '../context/AppContext';
import { placeName } from '../lib/geo';
import { LocationPicker } from './LocationPicker';

export const Header = ({ subtitle = 'Home', onRefresh, refreshing }) => {
  const {
    location,
    userCoords,
    locationStatus,
    detectLocation,
    navigateTo,
    notifications: allNotifications,
    markNotificationsRead,
    userProfile,
    partnerProfile,
    role
  } = useApp();

  const [showLocationMenu, setShowLocationMenu] = useState(false);
  const [showNotificationMenu, setShowNotificationMenu] = useState(false);

  const headerProfile = role === 'partner' ? partnerProfile : userProfile;
  const headerAvatar = headerProfile?.avatar;
  const headerInitial =
    (headerProfile?.name || 'K').trim().charAt(0).toUpperCase();
  const [avatarFailed, setAvatarFailed] = useState(false);

  // A new photo gets a fresh chance to load
  useEffect(() => setAvatarFailed(false), [headerAvatar]);

  // Read on the first screen after signing in, and tried again on the next
  // one if nothing was found
  useEffect(() => {
    if (!userCoords) {
      detectLocation();
    }
  }, []);

  const notifications = allNotifications.filter(
    n => n.target === 'member'
  );

  const hasUnread = notifications.some(n => n.unread);

  // Slides away while the page scrolls down, so the content gets the
  // whole screen, and comes back on any scroll up
  const headerRef = useRef(null);
  const [scrolledAway, setScrolledAway] = useState(false);

  useEffect(() => {
    const scroller = headerRef.current?.closest('[data-scroll-root]');

    if (!scroller) return undefined;

    let lastY = scroller.scrollTop;

    const onScroll = () => {
      const y = scroller.scrollTop;
      const delta = y - lastY;

      // Small movements add up until they count, so a finger resting
      // on the screen doesn't make the bar flicker
      if (Math.abs(delta) < 8) return;

      // Always shown in its own 64px at the top of the page
      setScrolledAway(delta > 0 && y > 64);
      lastY = y;
    };

    scroller.addEventListener('scroll', onScroll, { passive: true });

    return () => scroller.removeEventListener('scroll', onScroll);
  }, []);

  // Stays put while one of its menus is open
  const headerHidden =
    scrolledAway && !showNotificationMenu && !showLocationMenu;

  return (
    <>
      <header
        ref={headerRef}
        className={`sticky top-0 inset-x-0 z-40 bg-[#f8f9ff]/90 backdrop-blur-xl border-b border-slate-100 transition-transform duration-300 motion-reduce:transition-none focus-within:translate-y-0 ${
          headerHidden
            ? '-translate-y-full'
            : 'translate-y-0 shadow-[0_1px_8px_rgba(0,0,0,0.04)]'
        }`}
      >
        <div className="h-16 px-3 min-[360px]:px-4 flex items-center justify-between gap-2">

          {/* Logo & Location Cluster */}
          <div className="flex items-center gap-2 min-w-0">
            <button
              onClick={() => navigateTo('home', 'home')}
              className="flex items-center gap-2 text-left shrink-0 active:scale-95 transition-transform"
            >
              <img
                src="/logo.svg"
                alt="GigEzee Community Logo"
                className="h-7 min-[360px]:h-8 w-auto object-contain shrink-0"
              />
            </button>

            <div className="flex flex-col min-w-0">
              <div className="flex items-center gap-1">
                <span className="font-bold text-[17px] text-[#0b1c30] leading-none tracking-tight">
                  GigEzee
                </span>
                <span className="text-xs text-[#5a4136] opacity-70">
                  •
                </span>
                <span className="text-xs text-[#5a4136] font-medium truncate">
                  {subtitle}
                </span>
              </div>

              {/* Location Picker Button */}
              <button
                onClick={() => setShowLocationMenu(!showLocationMenu)}
                className="flex items-center gap-0.5 text-left text-primary min-h-[20px] group"
              >
                <span className="text-[11px] font-bold truncate max-w-[130px] min-[400px]:max-w-[180px] tab:max-w-none text-[#a14000]">
                  {placeName({ location, userCoords, locationStatus })}
                </span>

                <span className="material-symbols-outlined text-[15px] leading-none text-[#a14000] group-hover:translate-y-0.5 transition-transform">
                  expand_more
                </span>
              </button>
            </div>
          </div>

          {/* Right Action Icons */}
          <div className="flex items-center gap-1 shrink-0">

            {/* Reload what's on the page. Only shown on screens that
                pass a handler, so the rest of the app is unchanged. */}
            {onRefresh && (
              <button
                onClick={onRefresh}
                disabled={refreshing}
                aria-label={refreshing ? 'Refreshing' : 'Refresh page'}
                title="Refresh"
                className="w-10 h-10 flex items-center justify-center rounded-full text-[#0b1c30] hover:bg-[#eff4ff] active:scale-95 transition-all disabled:opacity-50"
              >
                <span
                  className={`material-symbols-outlined text-[22px] ${
                    refreshing ? 'animate-spin' : ''
                  }`}
                >
                  refresh
                </span>
              </button>
            )}

            {/* Notification Bell */}
            <div className="relative">
              <button
                aria-label="Notifications"
                onClick={() =>
                  setShowNotificationMenu(!showNotificationMenu)
                }
                className="w-10 h-10 flex items-center justify-center rounded-full text-[#0b1c30] relative hover:bg-[#eff4ff] active:scale-95 transition-all"
              >
                <span className="material-symbols-outlined text-[23px]">
                  notifications
                </span>

                {hasUnread && (
                  <span className="absolute top-2 right-2 w-2.5 h-2.5 rounded-full bg-[#ff6a00] ring-2 ring-[#f8f9ff]"></span>
                )}
              </button>

              {/* Notification Dropdown */}
              {showNotificationMenu && (
                <div className="absolute right-0 mt-2 w-72 bg-white rounded-2xl shadow-2xl border border-slate-100 p-3 z-50 animate-in fade-in slide-in-from-top-2 duration-150">
                  <div className="flex items-center justify-between pb-2 border-b border-slate-100 mb-2">
                    <span className="font-bold text-sm text-[#0b1c30]">
                      Notifications
                    </span>

                    <button
                      onClick={() => markNotificationsRead('member')}
                      className="text-[11px] font-semibold text-primary"
                    >
                      Mark all read
                    </button>
                  </div>

                  <div className="flex flex-col gap-2">
                    {notifications.length === 0 && (
                      <p className="text-xs text-slate-400 text-center py-4">
                        No notifications yet
                      </p>
                    )}

                    {notifications.map(n => (
                      <div
                        key={n.id}
                        className={`p-2 rounded-xl text-left transition-colors cursor-pointer ${
                          n.unread
                            ? 'bg-[#eff4ff]'
                            : 'hover:bg-slate-50'
                        }`}
                        onClick={() => {
                          setShowNotificationMenu(false);

                          if (n.screen) {
                            navigateTo(
                              n.screen,
                              n.tab || undefined
                            );
                          }
                        }}
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-bold text-xs text-[#0b1c30]">
                            {n.title}
                          </span>

                          <span className="text-[10px] text-slate-400">
                            {n.time}
                          </span>
                        </div>

                        <p className="text-[11px] text-slate-600 mt-0.5">
                          {n.desc}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* User Profile Avatar */}
            <button
              aria-label="User Profile"
              onClick={() => navigateTo('profile', 'profile')}
              title="View profile & settings"
              className="w-10 h-10 flex items-center justify-center rounded-full p-0.5 hover:ring-2 hover:ring-[#ff6a00]/30 active:scale-95 transition-all"
            >
              {headerAvatar && !avatarFailed ? (
                <img
                  alt="Profile"
                  className="w-8 h-8 rounded-full object-cover shadow-sm ring-1 ring-slate-200"
                  src={headerAvatar}
                  referrerPolicy="no-referrer"
                  onError={() => setAvatarFailed(true)}
                />
              ) : (
                // No photo (or it failed to load): show their initial
                <span className="w-8 h-8 rounded-full bg-[#ffdbcc] text-[#a14000] text-sm font-bold flex items-center justify-center shadow-sm ring-1 ring-slate-200">
                  {headerInitial}
                </span>
              )}
            </button>
          </div>
        </div>
      </header>

      {showLocationMenu && <LocationPicker onClose={() => setShowLocationMenu(false)} />}
    </>
  );
};