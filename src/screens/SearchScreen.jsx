import React, { useEffect, useRef, useState } from 'react';
import { Header } from '../components/Header';
import { NavigationBar } from '../components/NavigationBar';
import { JobList, NoMatchingJobs } from '../components/JobCard';
import { VoiceAssistant } from '../components/VoiceAssistant';
import { detectService } from '../lib/voiceIntent';
import { searchJobs } from '../lib/jobs';
import { useJobs } from '../lib/useJobs';

// The Search tab, for when you know what you need: type a job, a trade
// or a problem.
export const SearchScreen = () => {
  const [query, setQuery] = useState('');
  const { jobs, loading, failed, reload } = useJobs();
  const inputRef = useRef(null);

  // The tab is for typing, so the box is ready as soon as it opens
  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  // "Electrician" or "AC repair" isn't in any job's name, so the word
  // lists the voice assistant uses map it to the job it means
  const matchingJobs = searchJobs(jobs, query, detectService(query));

  // "My tap is leaking" -> Plumbing & Repair; anything else is searched
  // as it was said
  const handleVoiceResult = (spokenText) => {
    setQuery(detectService(spokenText) || spokenText);
  };

  return (
    <div className="flex-1 flex flex-col relative w-full bg-[#f8f9ff]">
      <Header subtitle="Search" />

      <main className="flex-1 flex flex-col relative w-full pb-6">
        {/* Search box */}
        <div className="px-4 pt-3 pb-2">
          <form
            role="search"
            onSubmit={(event) => {
              event.preventDefault();
              // Hides the phone keyboard so the results can be seen
              inputRef.current?.blur();
            }}
            className="flex items-center gap-2 bg-white rounded-2xl p-1.5 shadow-xs border border-slate-100 focus-within:border-[#ffb38a] transition-colors"
          >
            <div className="flex items-center gap-2 flex-1 pl-2 min-w-0">
              <span className="material-symbols-outlined text-slate-400 text-[20px] shrink-0">
                search
              </span>
              <input
                ref={inputRef}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                className="w-full bg-transparent text-[#0b1c30] placeholder:text-slate-400 text-sm focus:outline-none min-w-0 font-medium py-1.5"
                placeholder='Search "AC repair", "Electrician", "Elder care"...'
                type="text"
                enterKeyHint="search"
                aria-label="Search jobs"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => {
                    setQuery('');
                    inputRef.current?.focus();
                  }}
                  aria-label="Clear search"
                  className="text-slate-400 text-xs p-1"
                >
                  ✕
                </button>
              )}
            </div>
            <VoiceAssistant onResult={handleVoiceResult} />
          </form>
        </div>

        <section className="px-4 pt-2 flex flex-col gap-2.5">
          <h2 className="text-base font-bold text-[#0b1c30]">
            {query.trim() ? 'Matching jobs' : 'All jobs'}
          </h2>

          {!loading && !failed && query.trim() && matchingJobs.length === 0 ? (
            <NoMatchingJobs query={query} onClear={() => setQuery('')} />
          ) : (
            <JobList services={matchingJobs} loading={loading} failed={failed} onRetry={reload} />
          )}
        </section>
      </main>

      <NavigationBar />
    </div>
  );
};
