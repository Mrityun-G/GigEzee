import React from 'react';
import { useApp } from '../context/AppContext';
import { serviceCardImage } from '../lib/serviceImages';
import { durationLabel } from '../lib/jobs';

const PHOTO = 'w-24 aspect-[4/3] rounded-[12px] overflow-hidden shrink-0';

// One job a customer can book: its photo, name, what it covers and the
// price. Tapping it opens the job (`onOpen` runs first, to close a popup).
export const JobCard = ({ service, onOpen }) => {
  const { openJob } = useApp();
  const image = serviceCardImage(service.title);
  const length = durationLabel(service.duration_minutes);

  return (
    <button
      type="button"
      onClick={() => {
        onOpen?.();
        openJob(service);
      }}
      className="w-full bg-white rounded-2xl p-3 flex items-center gap-3 text-left border border-slate-100 shadow-[0_2px_10px_rgba(11,28,48,0.06)] active:scale-[0.99] transition-all"
    >
      {image ? (
        <img src={image} alt="" decoding="async" draggable={false} className={`${PHOTO} object-cover`} />
      ) : (
        <div
          className={`${PHOTO} flex items-center justify-center`}
          style={{
            backgroundColor: service.bg_color || '#e5eeff',
            color: service.icon_color || '#4e5c92'
          }}
        >
          <span className="material-symbols-outlined text-[30px]">
            {service.icon || 'home_repair_service'}
          </span>
        </div>
      )}

      <div className="flex-1 min-w-0">
        <h3 className="text-sm font-bold text-[#0b1c30] leading-tight">{service.title}</h3>

        {service.description && (
          <p className="mt-0.5 text-xs text-[#5a4136] leading-snug line-clamp-2">
            {service.description}
          </p>
        )}

        <p className="mt-1.5 flex items-center gap-1.5 text-xs">
          <span className="font-extrabold text-[#a14000]">
            {`₹${Number(service.price || 0).toLocaleString('en-IN')}`}
          </span>
          {length && <span className="text-slate-500">{`· ${length}`}</span>}
        </p>
      </div>

      <span className="material-symbols-outlined text-[#a14000] text-[20px] shrink-0">
        chevron_right
      </span>
    </button>
  );
};

const JobCardSkeleton = () => (
  <div className="bg-white rounded-2xl p-3 flex items-center gap-3 border border-slate-100">
    <div className={`${PHOTO} bg-slate-100 animate-pulse`} />
    <div className="flex-1 space-y-2">
      <div className="h-3.5 w-1/2 rounded bg-slate-100 animate-pulse" />
      <div className="h-3 w-5/6 rounded bg-slate-100 animate-pulse" />
    </div>
  </div>
);

// The list with its loading and failed states, as Home and Search show it
export const JobList = ({ services, loading, failed, onRetry, onOpen }) => {
  if (loading && services.length === 0) {
    return (
      <div className="flex flex-col gap-2.5">
        {Array.from({ length: 6 }, (_, index) => <JobCardSkeleton key={index} />)}
      </div>
    );
  }

  if (failed) {
    return (
      <div className="bg-white rounded-2xl p-6 text-center border border-slate-100">
        <span className="material-symbols-outlined text-slate-400 text-3xl">cloud_off</span>
        <p className="text-sm font-semibold text-[#0b1c30] mt-2">Couldn't load the jobs</p>
        <p className="text-xs text-slate-500 mt-1">Check your connection and try again.</p>
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 px-4 py-2 rounded-full bg-[#ff6a00] hover:bg-[#a14000] text-white text-xs font-bold active:scale-95 transition-all"
        >
          Try again
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2.5">
      {services.map((service) => (
        <JobCard key={service.id} service={service} onOpen={onOpen} />
      ))}
    </div>
  );
};

export const NoMatchingJobs = ({ query, onClear }) => (
  <div className="bg-white rounded-2xl p-6 text-center border border-slate-100">
    <span className="material-symbols-outlined text-slate-400 text-3xl">search_off</span>
    <p className="text-sm font-semibold text-[#0b1c30] mt-2">
      {`No jobs match "${query.trim()}"`}
    </p>
    <button
      type="button"
      onClick={onClear}
      className="mt-3 px-4 py-2 rounded-full bg-[#eff4ff] hover:bg-[#dce9ff] text-[#a14000] text-xs font-bold active:scale-95 transition-all"
    >
      Show all jobs
    </button>
  </div>
);
