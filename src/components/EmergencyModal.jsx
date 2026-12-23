
import React from 'react';
import { useApp } from '../context/AppContext';
import { useJobs } from '../lib/useJobs';
import { JobList } from './JobCard';

// Mounted only while open, so the jobs are loaded when they're needed
export const EmergencyModal = () => {
  const { isEmergencyModalOpen } = useApp();

  return isEmergencyModalOpen ? <EmergencySheet /> : null;
};

const EmergencySheet = () => {
  const app = useApp();
  const { jobs, loading, failed, reload } = useJobs();

  const {
    setIsEmergencyModalOpen,
    location
  } = app;

  // Optional dynamic values from AppContext.
  // Existing defaults are retained for compatibility.
  const emergencyWard =
    app.emergencyWard || 'Local Emergency Support';

  const emergencyCellName =
    app.emergencyCellName || 'Emergency Assistance';

  const emergencyPhone =
    app.emergencyPhone || '112';

  const emergencyPhoneLabel =
    app.emergencyPhoneLabel ||
    `Call Emergency Hotline (${emergencyPhone})`;

  const emergencyAlertMessage =
    app.emergencyAlertMessage ||
    `Emergency assistance information for ${
      location || 'your selected area'
    }. Choose a job below to send it to partners near you, or call the emergency hotline if anyone is in danger.`;


  const handleClose = () => {
    setIsEmergencyModalOpen(false);
  };

  return (
    <div
      className="
        fixed inset-0 z-[9998] isolate
        bg-black/60 backdrop-blur-xs
        flex items-end sm:items-center
        justify-center
        p-0 sm:p-4
        animate-in fade-in duration-200
      "
      onClick={handleClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="emergency-modal-title"
        className="
          relative z-[9999]
          w-full max-w-md
          bg-white
          rounded-t-[32px] sm:rounded-[32px]
          shadow-2xl
          flex flex-col
          overflow-hidden
          border border-red-100
          max-h-[90dvh]
          animate-in slide-in-from-bottom-8 duration-200
        "
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div
          className="
            shrink-0
            p-5
            bg-gradient-to-r from-red-600 to-[#ff6a00]
            text-white
            flex items-start justify-between
            gap-3
          "
        >
          <div className="flex items-center gap-3 min-w-0">
            <div
              className="
                w-11 h-11
                rounded-2xl
                bg-white/20
                backdrop-blur-md
                flex items-center justify-center
                text-white shrink-0
              "
            >
              <span
                className="
                  material-symbols-outlined
                  text-2xl
                "
              >
                water_drop
              </span>
            </div>

            <div className="min-w-0">
              <div className="flex items-center gap-1.5 flex-wrap">
                <span
                  className="
                    text-[11px]
                    font-extrabold
                    uppercase
                    tracking-wider
                    bg-white/25
                    px-2 py-0.5
                    rounded-full
                  "
                >
                  {emergencyWard}
                </span>
              </div>

              <h3
                id="emergency-modal-title"
                className="
                  font-extrabold
                  text-lg
                  tracking-tight
                  mt-1
                "
              >
                {emergencyCellName}
              </h3>

              {location && (
                <p className="text-xs text-white/85 mt-0.5 truncate">
                  {location}
                </p>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={handleClose}
            aria-label="Close emergency assistance"
            className="
              w-8 h-8
              rounded-full
              bg-white/20
              flex items-center justify-center
              text-white
              hover:bg-white/30
              transition-colors
              shrink-0
            "
          >
            <span
              className="
                material-symbols-outlined
                text-base
              "
            >
              close
            </span>
          </button>
        </div>

        {/* Emergency Information */}
        <div
          className="
            shrink-0
            p-4
            bg-red-50
            border-b border-red-100
            flex items-start gap-3
          "
        >
          <span
            className="
              material-symbols-outlined
              text-red-600
              text-xl
              shrink-0
            "
          >
            crisis_alert
          </span>

          <p
            className="
              text-xs
              text-red-900
              leading-snug
            "
          >
            {emergencyAlertMessage}

            {location && (
              <>
                {' '}
                <span className="font-bold">
                  Area: {location}.
                </span>
              </>
            )}
          </p>
        </div>

        {/* Services List */}
        <div
          className="
            p-4
            overflow-y-auto
            overscroll-contain
            space-y-2.5
            flex-1 min-h-0
            bg-[#f8f9ff]
          "
        >
          <h4
            className="
              text-xs
              font-bold
              text-slate-500
              uppercase
              tracking-wider
              px-1
            "
          >
            What do you need done?
          </h4>

          <JobList
            services={jobs}
            loading={loading}
            failed={failed}
            onRetry={reload}
            onOpen={handleClose}
          />
        </div>

        {/* Emergency Hotline */}
        <div
          className="
            shrink-0
            p-4
            bg-white
            border-t border-slate-100
            flex items-center gap-3
          "
        >
          <a
            href={`tel:${emergencyPhone}`}
            className="
              flex-1
              py-3 px-4
              rounded-full
              bg-red-600
              hover:bg-red-700
              text-white
              font-bold
              text-sm
              shadow-md
              flex items-center justify-center
              gap-2
              active:scale-95
              transition-all
              focus-visible:outline-none
              focus-visible:ring-2
              focus-visible:ring-red-500
              focus-visible:ring-offset-2
            "
          >
            <span
              className="
                material-symbols-outlined
                text-lg
              "
            >
              call
            </span>

            <span>{emergencyPhoneLabel}</span>
          </a>
        </div>
      </div>
    </div>
  );
};