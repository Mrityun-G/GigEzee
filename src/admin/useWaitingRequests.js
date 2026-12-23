import { useEffect, useRef } from 'react';
import { useResource } from './hooks';
import { useToast } from './ui';

/**
 * How many customers are waiting for staff to find them a partner. A new one
 * is announced wherever staff are in the portal, and as a desktop alert when
 * they are in another tab and have allowed those.
 */
export function useWaitingRequests(navigate) {
  const toast = useToast();
  const { data } = useResource('/admin/job-requests', undefined, { poll: 20000, background: true });
  const known = useRef(null);

  useEffect(() => {
    if (!data) return;

    const fresh = data.items.filter((item) => !known.current?.has(item.id));
    known.current = new Set(data.items.map((item) => item.id));

    if (!fresh.length) return;

    const text = fresh.length === 1
      ? `${fresh[0].customer?.name || 'A customer'} needs a partner for ${fresh[0].service}.`
      : `${fresh.length} customers need a partner.`;

    toast(text, 'critical');

    if (document.visibilityState === 'hidden' && 'Notification' in window && Notification.permission === 'granted') {
      try {
        const alert = new Notification('GigEzee: partner needed', { body: text, tag: 'gigezee-partner-needed' });
        alert.onclick = () => {
          window.focus();
          navigate('requests');
          alert.close();
        };
      } catch {
        // Android browsers only allow these from a service worker
      }
    }
  }, [data, navigate, toast]);

  return data?.items.length || 0;
}
