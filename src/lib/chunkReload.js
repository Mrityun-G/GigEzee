// Picking up a new release in a tab that was opened before it.
//
// Screens are downloaded when someone first goes to them (React.lazy),
// under file names that change with every build. After a deploy, a tab
// still running the old version asks for an old file name that no longer
// exists. Vercel answers with index.html, the browser refuses to run
// that as code, and the screen can't load: the person sees "Something
// went wrong". (6 Dec 2026: a customer finishing a job two minutes after
// a deploy hit this on the way to the payment screen.)
//
// Reloading the page loads the new version, so that is done once,
// quietly. The Android app ships its files inside the app, so this only
// happens on the web.

// The messages browsers use when a module can't be downloaded or run
const CHUNK_ERROR = new RegExp(
  [
    'Failed to fetch dynamically imported module', // Chrome, Edge
    'error loading dynamically imported module', // Firefox
    'Importing a module script failed', // Safari
    'Failed to load module script', // Chrome, when it gets HTML instead
    'Unable to preload CSS', // Vite, a screen's stylesheet
    'ChunkLoadError',
    'Loading chunk \\S+ failed'
  ].join('|'),
  'i'
);

export const isChunkLoadError = (error) =>
  CHUNK_ERROR.test(String(error?.message || error || ''));

const RELOADED_AT = 'gigezee-chunk-reload-at';

// At most one automatic reload a minute, so a file that is really missing
// (or a broken release) shows the error screen instead of reloading forever
const MIN_GAP_MS = 60 * 1000;

// Reloads the page to load the new version. Returns false when it
// didn't: offline (a reload would only show the browser's own error page)
// or already reloaded a moment ago.
export const reloadForNewVersion = () => {
  if (typeof window === 'undefined') return false;
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return false;

  try {
    const last = Number(window.sessionStorage.getItem(RELOADED_AT) || 0);

    if (Date.now() - last < MIN_GAP_MS) return false;

    window.sessionStorage.setItem(RELOADED_AT, String(Date.now()));
  } catch {
    // Without storage there is no way to stop a reload loop, so don't start one
    return false;
  }

  window.location.reload();
  return true;
};

// Wraps a lazy screen's import: on a chunk error it reloads instead of
// failing, and keeps the loading state on screen until the page goes
export const loadOrReload = (load) => () =>
  load().catch((error) => {
    if (isChunkLoadError(error) && reloadForNewVersion()) {
      return new Promise(() => {});
    }

    throw error;
  });
