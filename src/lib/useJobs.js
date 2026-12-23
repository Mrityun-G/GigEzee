import { useCallback, useEffect, useRef, useState } from 'react';
import { authorizedFetch } from './authorizedFetch';

// How often the list refreshes while a screen showing it is open
const REFRESH_MS = 2 * 60 * 1000;

// The jobs customers can book, in the order staff set. `failed` is only
// true while there is nothing to show; a failed refresh keeps the list.
export const useJobs = () => {
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const activeRef = useRef(true);

  const reload = useCallback(async () => {
    try {
      const services = await authorizedFetch('/services/');

      if (activeRef.current) {
        setJobs(services);
        setFailed(false);
      }

      return true;
    } catch (error) {
      console.error('Failed to load jobs:', error);
      if (activeRef.current) setFailed(true);
      return false;
    } finally {
      if (activeRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    activeRef.current = true;
    reload();

    const refreshIfVisible = () => {
      if (document.visibilityState === 'visible') reload();
    };

    const timer = setInterval(refreshIfVisible, REFRESH_MS);
    document.addEventListener('visibilitychange', refreshIfVisible);

    return () => {
      activeRef.current = false;
      clearInterval(timer);
      document.removeEventListener('visibilitychange', refreshIfVisible);
    };
  }, [reload]);

  return { jobs, loading, failed: failed && jobs.length === 0, reload };
};
