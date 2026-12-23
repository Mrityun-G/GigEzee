import React, { useEffect, useState } from 'react';
import { useApp } from '../context/AppContext';
import { checkDiagnosisAvailable } from '../lib/diagnosis';
import { Header } from '../components/Header';
import { NavigationBar } from '../components/NavigationBar';
import { JobList, NoMatchingJobs } from '../components/JobCard';
import { VoiceAssistant } from '../components/VoiceAssistant';
import { detectService } from '../lib/voiceIntent';
import { searchJobs } from '../lib/jobs';
import { useJobs } from '../lib/useJobs';

export const UserHomeScreen = () => {
  const {
    openJob,
    setIsEmergencyModalOpen,
    navigateTo,
    showToast
  } = useApp();

  // GigEzee AI is only offered when the backend has it configured
  const [aiAvailable, setAiAvailable] = useState(false);

  useEffect(() => {
    let cancelled = false;

    checkDiagnosisAvailable().then((available) => {
      if (!cancelled) setAiAvailable(available);
    });

    return () => {
      cancelled = true;
    };
  }, []);

  const [searchQuery, setSearchQuery] = useState('');
  const { jobs, loading, failed, reload } = useJobs();
  const [refreshing, setRefreshing] = useState(false);

  // The header's refresh says how it went, since an unchanged list looks
  // the same either way
  const refreshPage = async () => {
    if (refreshing) return;

    setRefreshing(true);
    const refreshed = await reload();
    setRefreshing(false);

    showToast(
      refreshed ? 'Page refreshed' : 'Could not refresh. Please check your connection.'
    );
  };

  const matchingJobs = searchJobs(jobs, searchQuery, detectService(searchQuery));

  // "I need a plumber, the water is leaking" -> open that job
  const handleVoiceResult = (spokenText) => {
    const job = jobs.find((item) => item.title === detectService(spokenText));

    if (job) {
      openJob(job);
      return;
    }

    // Not a job we recognise: search for what was said instead
    setSearchQuery(spokenText);
    showToast(`Searching for "${spokenText}"`);
  };

  return (
    <div className="flex-1 flex flex-col relative w-full bg-[#f8f9ff]">
      <Header
        subtitle="Home"
        onRefresh={refreshPage}
        refreshing={refreshing}
      />

      <main className="flex-1 flex flex-col relative w-full pb-6">
        {/* Search & Filter Bar Section */}
        <div className="px-4 pt-3 pb-1">
          <div className="flex items-center gap-2 bg-white rounded-2xl p-1.5 shadow-xs border border-slate-100">
            <div className="flex items-center gap-2 flex-1 pl-2 min-w-0">
              <span className="material-symbols-outlined text-slate-400 text-[20px] shrink-0">
                search
              </span>
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full bg-transparent text-[#0b1c30] placeholder:text-slate-400 text-xs focus:outline-none min-w-0 font-medium"
                placeholder='Search "AC repair", "Electrician", "Elder care"...'
                type="text"
              />
              {searchQuery && (
                <button onClick={() => setSearchQuery('')} className="text-slate-400 text-xs p-1">
                  ✕
                </button>
              )}
            </div>
            <VoiceAssistant onResult={handleVoiceResult} />
          </div>
        </div>

        {/* Community Broadcast / Emergency Card */}
        <div className="px-4 py-1.5">
          <div
            onClick={() => setIsEmergencyModalOpen(true)}
            className="relative overflow-hidden rounded-2xl bg-gradient-to-r from-[#ff6a00] via-[#a14000] to-[#7b2f00] text-white p-4 shadow-md cursor-pointer hover:shadow-lg transition-all active:scale-98"
          >
            {/* Decorative pattern */}
            <div className="absolute -right-4 -bottom-6 opacity-15 pointer-events-none">
              <svg fill="none" height="120" viewBox="0 0 100 100" width="120">
                <circle cx="50" cy="50" r="45" stroke="currentColor" strokeDasharray="6 6" strokeWidth="8" />
                <path d="M50 15V85M15 50H85" stroke="currentColor" strokeLinecap="round" strokeWidth="8" />
              </svg>
            </div>

            <div className="relative z-10 flex flex-col gap-1">
              <div className="flex items-center justify-between">
                <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-white/20 backdrop-blur-xs text-white">
                  <span className="material-symbols-outlined text-[13px]">water_drop</span>
                  <span className="text-[10px] tracking-wide uppercase font-bold">Monsoon Drive</span>
                </div>
              </div>

              <div className="flex flex-col mt-0.5">
                <h2 className="text-base font-extrabold text-white leading-tight">
                  Community Help Desk
                </h2>
                <p className="text-xs text-white/90 mt-0.5 leading-snug">
                  Ward monsoon preparedness is active! Need sandbags or immediate rooftop leak fixes? Tap here.
                </p>
              </div>

              <div className="pt-2 flex items-center justify-between">
                <button className="flex items-center gap-1 text-xs text-white font-bold hover:underline">
                  <span>Request Emergency Aid</span>
                  <span className="material-symbols-outlined text-[15px]">arrow_forward</span>
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* The jobs. Tapping one opens it; partners aren't listed anywhere,
            because the request goes to everyone nearby. */}
        <div className="px-4 pt-3 pb-3 flex flex-col gap-2.5">
          <div>
            <h2 className="text-base font-bold text-[#0b1c30]">What do you need done?</h2>
            <p className="text-xs text-[#5a4136]">
              Choose a job. We'll send it to partners near you.
            </p>
          </div>

          {!loading && !failed && searchQuery.trim() && matchingJobs.length === 0 ? (
            <NoMatchingJobs query={searchQuery} onClear={() => setSearchQuery('')} />
          ) : (
            <JobList services={matchingJobs} loading={loading} failed={failed} onRetry={reload} />
          )}
        </div>

        {/* Don't know what's wrong? Tell GigEzee AI, then show it. */}
        {aiAvailable && (
          <div className="px-4 pb-3">
            <button
              onClick={() => navigateTo('diagnose', 'home')}
              className="w-full bg-white rounded-2xl p-3.5 shadow-xs border border-[#ffdbcc] flex items-center gap-3 text-left hover:bg-[#fff8f4] active:scale-[0.99] transition-all"
            >
              <div className="w-11 h-11 rounded-full bg-[#ffdbcc] text-[#a14000] flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[22px]">
                  forum
                </span>
              </div>

              <div className="min-w-0 flex-1">
                <p className="text-sm font-bold text-[#0b1c30]">
                  Not sure what's wrong?
                </p>
                <p className="text-[11px] text-[#5a4136] leading-snug">
                  Tell GigEzee AI about it, then show it a photo
                </p>
              </div>

              <span className="material-symbols-outlined text-[#a14000] text-[20px] shrink-0">
                chevron_right
              </span>
            </button>
          </div>
        )}

        {/* Neighbor Trust Guarantee */}
        <div className="px-4 pb-2">
          <div className="bg-[#eff4ff] rounded-2xl p-3 flex items-center gap-3 shadow-2xs border border-slate-100">
            <div className="w-10 h-10 rounded-full bg-[#6ffbbe] text-[#002113] flex items-center justify-center shrink-0">
              <span className="material-symbols-outlined text-2xl">handshake</span>
            </div>
            <div className="flex flex-col min-w-0">
              <h4 className="text-xs font-bold text-[#0b1c30]">The GigEzee Neighbor Guarantee</h4>
              <p className="text-[11px] text-[#5a4136] mt-0.5 leading-snug">
                Fair, upfront prices with no hidden charges. Every partner is identity-checked and vouched for by local residents.
              </p>
            </div>
          </div>
        </div>
      </main>

      <NavigationBar />
    </div>
  );
};
