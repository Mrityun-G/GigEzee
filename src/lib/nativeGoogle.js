// "Continue with Google" inside the Android apps.
//
// Google blocks its sign-in page in an app's built-in browser, so the app
// opens Android's own account chooser instead. That returns a Google ID
// token, which Firebase then takes for the same account as on the website.
//
// Needs the app's signing fingerprint in Firebase; see
// docs/ANDROID-GOOGLE-SIGN-IN.md.

let plugin = null;

export const isAndroidApp = () =>
  typeof window !== 'undefined' && Boolean(window.Capacitor?.isNativePlatform?.());

// Wrapped in an object: a Capacitor plugin answers to any name, "then"
// included, so a promise that resolved to one would never settle
const loadPlugin = () => {
  plugin ??= import('@capacitor-firebase/authentication').then(
    (module) => ({ google: module.FirebaseAuthentication })
  );

  return plugin;
};

// Android gives its reason only as text, so it is turned into the codes
// the website's sign-in already handles
const errorCode = (err) => {
  const message = err?.message || '';

  // Fingerprint missing in Firebase (28444, or 10 from older Play Services),
  // or an app built without google-services.json. "Account reauth failed" is
  // the same fault, but Android reports it as if the person had cancelled.
  if (/\[28444\]|developer console|\b10: |reauth|not implemented/i.test(message)) {
    return 'google/not-set-up';
  }
  if (/cancel/i.test(message)) return 'auth/user-cancelled';
  if (/no credentials? available/i.test(message)) return 'google/no-account';
  if (/network|\[7\]|\b7: /i.test(message)) return 'auth/network-request-failed';

  return err?.code;
};

export const chooseGoogleAccount = async () => {
  const { google } = await loadPlugin();

  try {
    const { credential } = await google.signInWithGoogle({ skipNativeAuth: true });
    if (!credential?.idToken) throw new Error('Google returned no ID token');
    return credential.idToken;
  } catch (err) {
    throw Object.assign(new Error(err?.message || 'Google sign-in failed'), {
      code: errorCode(err)
    });
  }
};

// On logout, so the next person on this phone is asked which account to use
export const forgetGoogleAccount = async () => {
  if (!isAndroidApp()) return;

  try {
    const { google } = await loadPlugin();
    await google.signOut();
  } catch {
    // Logging out of GigEzee has already worked
  }
};
