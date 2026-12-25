// Live GPS sharing inside the Android partner app.
//
// A web page stops getting positions once another app (Google Maps, say)
// covers it or the phone is locked, so the app hands the job to Android:
// LiveLocationService.java reads the GPS and writes it to Firebase itself,
// with a notification showing while it does. The website keeps using the
// browser's own GPS.

import { isAndroidApp } from './nativeGoogle.js';

let plugin = null;

// Starts and stops wait for each other, so stopping one job's sharing
// can't end the next one's
let queue = Promise.resolve();

const inOrder = (step) => {
  queue = queue.then(step);
  return queue;
};

// Wrapped in an object: a Capacitor plugin answers to any name, "then"
// included, so a promise that resolved to one would never settle
const loadPlugin = () => {
  plugin ??= import('@capacitor/core').then(({ registerPlugin }) => ({
    liveLocation: registerPlugin('LiveLocation')
  }));

  return plugin;
};

export const canShareInBackground = () =>
  isAndroidApp() &&
  Boolean(window.Capacitor.PluginHeaders?.some(({ name }) => name === 'LiveLocation'));

const stopNative = async () => {
  try {
    const { liveLocation } = await loadPlugin();
    await liveLocation.stop();
  } catch (error) {
    console.warn('Live location could not stop:', error?.message);
  }
};

// Shares until the returned function is called; that also removes the
// position from Firebase, and resolves once it is gone.
//   url       the place in the Firebase database to write to (….json)
//   getToken  (forceRefresh) => the partner's Firebase ID token
//   onError   told 'BLOCKED' or 'UNAVAILABLE' if it couldn't start
//   onStopped told when it ended by itself or from the notification
export const shareInBackground = ({ url, getToken, notification, onError, onStopped }) => {
  let listeners = [];
  let ended = false;
  let renewing = false;

  const end = () => {
    ended = true;
    listeners.forEach((listener) => listener.remove());
    listeners = [];
  };

  const start = async () => {
    if (ended) return;

    const { liveLocation } = await loadPlugin();

    listeners = await Promise.all([
      liveLocation.addListener('stopped', ({ reason } = {}) => {
        if (ended) return;
        end();
        if (reason === 'blocked') onError('BLOCKED');
        else onStopped(reason);
      }),
      // Tokens last an hour, and a trip can take longer
      liveLocation.addListener('tokenExpired', async () => {
        if (renewing) return;
        renewing = true;

        try {
          await liveLocation.setToken({ token: await getToken(true) });
        } catch (error) {
          console.warn('Could not renew the location token:', error?.message);
        } finally {
          renewing = false;
        }
      })
    ]);

    // A fresh token lasts longest; offline, the saved one may still do
    const token = await getToken(true).catch(() => getToken(false));

    if (!ended) await liveLocation.start({ url, token, ...notification });
  };

  inOrder(() => start().catch((error) => {
    if (ended) return;
    end();
    console.warn('Live location could not start:', error?.message);
    onError(error?.code === 'BLOCKED' ? 'BLOCKED' : 'UNAVAILABLE');
  }));

  return () => {
    end();

    return inOrder(() => {
      // Listeners added while it was still starting
      end();
      return stopNative();
    });
  };
};

// Android keeps sharing when the app's screen is reloaded, but the reloaded
// screen knows nothing of it, so it is stopped before starting afresh.
export const stopLeftoverSharing = async () => {
  if (canShareInBackground()) await inOrder(stopNative);
};
