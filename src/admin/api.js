import { DEMO, adminAuth } from './firebase';

export const BACKEND_URL = (import.meta.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');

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
export const adminFetch = async (path, { method = 'GET', body, params, signal, raw = false } = {}) => {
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
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {})
      },
      body: body !== undefined ? JSON.stringify(body) : undefined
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
    throw new ApiError(messageFrom(data, response.status), response.status, code);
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

/** A photo the backend serves publicly by ID (job photos, AI photos). */
export const mediaUrl = (path) => {
  if (!path) return null;
  return /^https?:\/\//.test(path) ? path : `${BACKEND_URL}${path}`;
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
