import { DEMO, adminAuth } from './firebase';
import { onCurrentServer } from '../lib/photoLinks';

export const BACKEND_URL = (import.meta.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');

// ---------------------------------------------------------------------------
// The portal session. The backend issues it at sign-in (POST /admin/session)
// and wants it on every admin request as well as the Firebase token. It lives
// in sessionStorage: it dies with the tab, and other sites can't read it.
// ---------------------------------------------------------------------------

const SESSION_KEY = 'gigezee-admin-session';

export const portalSession = {
  get: () => {
    try {
      return window.sessionStorage.getItem(SESSION_KEY);
    } catch {
      return null;
    }
  },
  set: (token) => {
    try {
      if (token) window.sessionStorage.setItem(SESSION_KEY, token);
    } catch {
      // Private mode without storage: the session lasts until reload
    }
  },
  clear: () => {
    try {
      window.sessionStorage.removeItem(SESSION_KEY);
    } catch {
      // Nothing stored
    }
  }
};

const SESSION_ENDED = new Set(['admin_session_required', 'admin_session_expired']);

// Set by the sign-in screen: what to do when the backend says the session is over
let sessionLost = null;

export const onSessionLost = (handler) => {
  sessionLost = handler;
};

// Render's free plan can take a minute to wake up; give it the same room
// as the apps do (lib/authorizedFetch.js)
const TIMEOUT_MS = 90000;

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const messageFrom = (body, status) => {
  const detail = body?.detail;

  // FastAPI validation errors arrive as a list
  if (Array.isArray(detail)) {
    return detail.map((item) => String(item.msg).replace(/^Value error, /, '')).join(' · ');
  }

  if (detail && typeof detail === 'object') {
    return detail.message || 'Request failed';
  }

  return detail || `Request failed (${status})`;
};

const buildUrl = (path, params) => {
  const url = new URL(path.startsWith('http') ? path : `${BACKEND_URL}${path}`);

  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      url.searchParams.set(key, String(value));
    }
  });

  return url.toString();
};

/**
 * Calls the backend as the signed-in staff member. Returns the parsed JSON,
 * or the Response itself with { raw: true } (for downloads). Throws
 * ApiError with the backend's message.
 */
export const adminFetch = async (path, { method = 'GET', body, params, signal, raw = false, quiet = false, form } = {}) => {
  const user = adminAuth?.currentUser;

  if (!user && !DEMO) {
    throw new ApiError('Please sign in again.', 401);
  }

  const token = DEMO ? 'demo' : await user.getIdToken();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);

  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener('abort', () => controller.abort(), { once: true });
  }

  let response;

  try {
    response = await fetch(buildUrl(path, params), {
      method,
      signal: controller.signal,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(portalSession.get() ? { 'X-Admin-Session': portalSession.get() } : {}),
        // A FormData body sets its own multipart boundary
        ...(body !== undefined && !form ? { 'Content-Type': 'application/json' } : {})
      },
      body: form || (body !== undefined ? JSON.stringify(body) : undefined)
    });
  } catch (failure) {
    if (signal?.aborted) throw failure;

    if (failure.name === 'AbortError') {
      throw new ApiError('The server is taking too long to answer. Please try again.', 0);
    }

    throw new ApiError("Couldn't reach the GigEzee server. Check your connection.", 0);
  } finally {
    clearTimeout(timer);
  }

  if (raw && response.ok) {
    return response;
  }

  const data = await response.json().catch(() => null);

  if (!response.ok) {
    const code = data?.detail && typeof data.detail === 'object' ? data.detail.code : undefined;
    const error = new ApiError(messageFrom(data, response.status), response.status, code);

    // The session ended (signed out elsewhere, idle, revoked): back to sign-in
    if (response.status === 401 && SESSION_ENDED.has(code)) {
      portalSession.clear();

      if (!quiet) sessionLost?.(error.message);
    }

    throw error;
  }

  return data;
};

const filenameFrom = (response, fallback) => {
  const header = response.headers.get('Content-Disposition') || '';
  const match = header.match(/filename="?([^";]+)"?/i);
  return match ? match[1] : fallback;
};

/** Downloads a protected file (a report) and saves it. */
export const downloadFile = async (path, params, fallbackName) => {
  const response = await adminFetch(path, { params, raw: true });
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);

  const link = document.createElement('a');
  link.href = url;
  link.download = filenameFrom(response, fallbackName);
  document.body.appendChild(link);
  link.click();
  link.remove();

  setTimeout(() => URL.revokeObjectURL(url), 60000);

  return Number(response.headers.get('X-Report-Rows')) || null;
};

/**
 * Opens a staff-only file (an ID document) in a new tab. The tab is opened
 * straight away, inside the click, so the browser doesn't block it as a
 * pop-up; the file is put into it once it has downloaded.
 */
export const openProtectedFile = async (path) => {
  const tab = window.open('', '_blank');

  try {
    const response = await adminFetch(path, { raw: true });
    const url = URL.createObjectURL(await response.blob());

    if (tab) {
      tab.opener = null;
      tab.location.href = url;
    } else {
      window.open(url, '_blank', 'noopener');
    }

    setTimeout(() => URL.revokeObjectURL(url), 120000);
  } catch (error) {
    tab?.close();
    throw error;
  }
};

/** Opens a short-lived signed link (evidence) in a new tab, inside the click. */
export const openSignedLink = async (path) => {
  const tab = window.open('', '_blank');

  try {
    const { url } = await adminFetch(path);
    const target = /^https?:\/\//.test(url) ? url : `${BACKEND_URL}${url}`;

    if (tab) {
      tab.opener = null;
      tab.location.href = target;
    } else {
      window.open(target, '_blank', 'noopener');
    }
  } catch (error) {
    tab?.close();
    throw error;
  }
};

/** A photo the backend serves publicly by ID (job photos, AI photos). */
export const mediaUrl = (path) => {
  if (!path) return null;
  return /^https?:\/\//.test(path) ? onCurrentServer(path, BACKEND_URL) : `${BACKEND_URL}${path}`;
};

/** Round trip to the API, for the monitoring page. */
export const pingBackend = async () => {
  const started = performance.now();

  try {
    const response = await fetch(`${BACKEND_URL}/health`, { cache: 'no-store' });
    return { ok: response.ok, ms: Math.round(performance.now() - started) };
  } catch {
    return { ok: false, ms: null };
  }
};
