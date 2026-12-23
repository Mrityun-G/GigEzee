import { useCallback, useEffect, useRef, useState } from 'react';
import { adminFetch } from './api';

const changes = new EventTarget();

/**
 * Says a staff action changed something, so every list and panel on screen
 * reloads: approving a partner in the side panel must also update the list
 * underneath it.
 */
export const announceChange = () => changes.dispatchEvent(new Event('change'));

/**
 * Loads a backend resource and keeps it fresh.
 *
 * While it reloads (new filters, a poll, reload(), a staff action anywhere
 * on the page) the previous data stays on screen - the page dims rather than
 * flashing empty - and `refreshing` says so. Pass `poll` (ms) to refresh on
 * a timer while the tab is visible, or always with `background`. Loads the server records in the audit
 * trail (a chat, evidence, bank numbers) pass `followChanges: false`, so
 * an action elsewhere doesn't log another view.
 */
export function useResource(path, params, { enabled = true, poll = 0, background = false, followChanges = true } = {}) {
  const [state, setState] = useState({ data: null, error: null, loading: Boolean(path && enabled) });
  const [tick, setTick] = useState(0);
  const key = `${path}?${JSON.stringify(params || {})}`;

  useEffect(() => {
    if (!path || !enabled) {
      setState((previous) => ({ ...previous, loading: false }));
      return undefined;
    }

    const controller = new AbortController();
    setState((previous) => ({ ...previous, loading: true }));

    adminFetch(path, { params, signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setState({ data, error: null, loading: false });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setState((previous) => ({ ...previous, error, loading: false }));
      });

    return () => controller.abort();
    // `key` stands for path + params
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, tick, enabled]);

  useEffect(() => {
    if (!poll || !enabled) return undefined;

    const id = setInterval(() => {
      if (background || document.visibilityState === 'visible') setTick((value) => value + 1);
    }, poll);

    return () => clearInterval(id);
  }, [poll, enabled, background]);

  // An action usually asks twice at once (the panel's own reload, then
  // announceChange): one fetch answers both, rather than a second one
  // cancelling the first
  const queued = useRef(false);
  const reload = useCallback(() => {
    if (queued.current) return;
    queued.current = true;

    queueMicrotask(() => {
      queued.current = false;
      setTick((value) => value + 1);
    });
  }, []);

  useEffect(() => {
    if (!enabled || !followChanges) return undefined;

    changes.addEventListener('change', reload);
    return () => changes.removeEventListener('change', reload);
  }, [enabled, followChanges, reload]);

  return {
    data: state.data,
    error: state.error,
    loading: state.loading && !state.data,
    refreshing: state.loading && Boolean(state.data),
    reload
  };
}

/** The value, once it has stopped changing for `delay` ms (search boxes). */
export function useDebounced(value, delay = 300) {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(id);
  }, [value, delay]);

  return debounced;
}

/**
 * The rendered width of an element, kept up to date as it resizes. Returns a
 * callback ref, so it also works for an element that appears later.
 */
export function useWidth() {
  const [width, setWidth] = useState(0);
  const observer = useRef(null);

  const ref = useCallback((element) => {
    observer.current?.disconnect();
    observer.current = null;

    if (!element) return;

    setWidth(element.getBoundingClientRect().width);
    observer.current = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.current.observe(element);
  }, []);

  useEffect(() => () => observer.current?.disconnect(), []);

  return [ref, width];
}

/** Filters that reset the page number when they change. */
export function usePagedFilters(initial) {
  const [filters, setFilters] = useState({ page: 1, ...initial });

  const setFilter = useCallback((name, value) => {
    setFilters((previous) => ({
      ...previous,
      [name]: value,
      page: name === 'page' ? value : 1
    }));
  }, []);

  return [filters, setFilter, setFilters];
}

/** Runs an action with a busy flag; the error is handed to onError. */
export function useAction(onError) {
  const [busy, setBusy] = useState(false);

  const run = useCallback(async (action) => {
    setBusy(true);

    try {
      return await action();
    } catch (error) {
      onError?.(error);
      return undefined;
    } finally {
      setBusy(false);
    }
  }, [onError]);

  return [busy, run];
}
