import { auth } from './firebase';

export const BACKEND_URL =
  import.meta.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000';

// A release build that fell back to localhost, or that points at a private
// address, reaches nothing from a real phone: every call then hangs until it
// times out and the app looks frozen. Say so loudly at startup rather than
// letting it be discovered one stuck screen at a time.
if (import.meta.env.PROD && /\/\/(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(BACKEND_URL)) {
  console.error(
    `[GigEzee] VITE_BACKEND_URL is "${BACKEND_URL}" - a local address. ` +
    'This build can only reach the backend from the same network. ' +
    'Set VITE_BACKEND_URL to the public backend URL and rebuild.'
  );
}

// Measured 2026-10-20: the API on Render's free plan answers in ~1.2s warm,
// but takes 64s when it has slept (~15 min idle). The timeout has to clear
// that, or the first call after a quiet spell is cancelled just before it
// would have succeeded. It still bounds a request to an unreachable
// address, which otherwise hangs for as long as the phone allows.
const DEFAULT_TIMEOUT_MS = 90000;

// Staff using the in-app staff screen need an admin session as well as
// their sign-in (see backend/app/admin_sessions.py). It is started on the
// first admin call that asks for it and kept for this tab only.
const STAFF_SESSION_KEY = 'gigezee-staff-session';
const SESSION_ENDED = ['admin_session_required', 'admin_session_expired'];

const isAdminPath = (path) =>
  /^\/(admin|payouts\/admin)(\/|$)/.test(path.startsWith('http') ? new URL(path).pathname : path);

const staffSession = {
  get: () => {
    try {
      return window.sessionStorage.getItem(STAFF_SESSION_KEY);
    } catch {
      return null;
    }
  },
  set: (token) => {
    try {
      if (token) window.sessionStorage.setItem(STAFF_SESSION_KEY, token);
      else window.sessionStorage.removeItem(STAFF_SESSION_KEY);
    } catch {
      // No storage: a new session is started when needed
    }
  }
};

// Calls the backend as the signed-in user: it sends their Firebase ID
// token, which the backend checks before showing or changing their data.
// Returns the JSON body, or throws with the backend's message.
//
// Pass a FormData body to upload a file: the Content-Type header is left
// off so the browser can set its own multipart boundary.
export const authorizedFetch = async (path, options = {}) => {
  const user = auth?.currentUser;

  if (!user) {
    throw new Error('Please sign in again.');
  }

  const token = await user.getIdToken();

  const { timeoutMs = DEFAULT_TIMEOUT_MS, signal, retried = false, ...rest } = options;
  const adminCall = isAdminPath(path);

  const isFormData =
    typeof FormData !== 'undefined' && rest.body instanceof FormData;

  // Give up on our own terms. Without this the request sits open for as
  // long as the platform allows, which on Android can be minutes.
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  // Respect a caller that wants to cancel early (e.g. a screen unmounting)
  if (signal) {
    if (signal.aborted) {
      controller.abort();
    } else {
      signal.addEventListener('abort', () => controller.abort(), { once: true });
    }
  }

  let response;

  try {
    response = await fetch(
      path.startsWith('http') ? path : `${BACKEND_URL}${path}`,
      {
        ...rest,
        signal: controller.signal,
        headers: {
          ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
          Authorization: `Bearer ${token}`,
          ...(adminCall && staffSession.get() ? { 'X-Admin-Session': staffSession.get() } : {}),
          ...(options.headers || {})
        }
      }
    );
  } catch (failure) {
    // A caller that cancelled deliberately wants its own error through
    if (signal?.aborted) {
      throw failure;
    }

    if (failure.name === 'AbortError') {
      throw new Error("GigEzee is taking too long to answer. Please try again.");
    }

    throw new Error("Couldn't reach GigEzee. Please check your connection.");
  } finally {
    clearTimeout(timer);
  }

  const body = await response.json().catch(() => null);

  if (!response.ok) {
    // FastAPI validation errors arrive as a list; some errors carry a code
    const raw = body?.detail;
    const code = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw.code : undefined;
    const detail = Array.isArray(raw)
      ? raw.map((item) => String(item.msg).replace(/^Value error, /, '')).join(' · ')
      : code ? raw.message : raw;

    // A staff call without a live admin session: start one, then retry once
    if (response.status === 401 && adminCall && SESSION_ENDED.includes(code) && !retried) {
      staffSession.set(null);
      const profile = await authorizedFetch('/admin/session', { method: 'POST', retried: true });
      staffSession.set(profile?.session_token);
      return authorizedFetch(path, { ...options, retried: true });
    }

    // Staff with two-step verification sign in through the admin portal,
    // which asks for the authenticator code; this screen can't
    const twoStep = ['mfa_required', 'mfa_invalid', 'mfa_locked', 'mfa_enrollment_required'].includes(code);
    const error = new Error(
      twoStep
        ? 'Your staff account uses two-step verification. Open the GigEzee admin portal to sign in with your authenticator code.'
        : detail || `Request failed (${response.status})`
    );
    error.status = response.status;
    error.code = code;

    throw error;
  }

  return body;
};

// Same thing, but returns null instead of throwing when the record isn't
// there yet — a 404 is a normal answer for "has this synced?" lookups.
export const authorizedFetchOrNull = async (path, options = {}) => {
  try {
    return await authorizedFetch(path, options);
  } catch (error) {
    if (error.status === 404) {
      return null;
    }

    throw error;
  }
};
