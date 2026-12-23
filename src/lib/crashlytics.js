// Firebase Crashlytics, for the Android apps only.
//
// The native SDK reports crashes of the Android app itself on its own
// (Java exceptions, the app freezing). A JavaScript error doesn't stop
// the app, so Crashlytics never sees those unless they are handed over:
// errorTracking.js passes each one here as well as to our own backend.
//
// On the website this does nothing, and the plugin isn't downloaded.
// An app built without android/app/google-services.json has no
// Crashlytics; the calls then fail quietly.

const MAX_FRAMES = 50;

let app = 'member';
let plugin = null;

const isAndroidApp = () =>
  typeof window !== 'undefined' && Boolean(window.Capacitor?.isNativePlatform?.());

// Wrapped in an object: a Capacitor plugin answers to any name, "then"
// included, so a promise that resolved to one would never settle
const loadPlugin = () => {
  plugin ??= import('@capacitor-firebase/crashlytics').then(
    (module) => ({ crashlytics: module.FirebaseCrashlytics })
  );

  return plugin;
};

// Turns a browser stack into the frames Crashlytics groups reports by:
//   at load (https://localhost/assets/index-a1.js:3:120)
// The built files put thousands of characters on one line, so the column
// is kept too, next to the file name.
export const parseStack = (stack) =>
  String(stack || '')
    .split('\n')
    .map((line) => line.match(/^\s*at (?:(.*?) \()?(.*?):(\d+):(\d+)\)?\s*$/))
    .filter(Boolean)
    .slice(0, MAX_FRAMES)
    .map(([, name, file, line, column]) => ({
      functionName: name || '(anonymous)',
      fileName: `${file.split(/[?#]/)[0].split('/').pop()} (col ${column})`,
      lineNumber: Number(line)
    }));

// Crashlytics can show both apps as one (see withEveryApp in
// tools/build-apks.mjs); the "app" key says which one a report came from
export const startCrashlytics = async (portal) => {
  app = portal;

  if (!isAndroidApp()) return;

  try {
    const { crashlytics } = await loadPlugin();
    await crashlytics.setCustomKey({ key: 'app', value: app, type: 'string' });
  } catch {
    // Not set up in this build
  }
};

// Nothing that identifies the customer is added: no account id, name or
// phone number. Those stay with our own backend's copy of the report.
export const sendToCrashlytics = async ({ message, stack, source, screen, app_version }) => {
  if (!isAndroidApp()) return;

  try {
    const { crashlytics } = await loadPlugin();
    const stacktrace = parseStack(stack);

    await crashlytics.recordException({
      message,
      ...(stacktrace.length ? { stacktrace } : {}),
      keysAndValues: Object.entries({ app, source, screen, app_version }).map(
        ([key, value]) => ({ key, value: String(value), type: 'string' })
      )
    });
  } catch {
    // Reporting a crash must never cause one
  }
};
