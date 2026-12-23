# Google sign-in in the Android apps

"Continue with Google" opens Android's own account chooser. People get the
same GigEzee account as on the website.

Google only answers apps it knows, so each signing key that builds the apps
has to be registered in Firebase once.

## Register a signing key (once per key, for each app)

1. Find the key's SHA-1. For test APKs from `npm run apk`, on the computer
   that builds them:

   ```bash
   keytool -list -v -keystore ~/.android/debug.keystore -storepass android
   ```

   For Google Play, copy the SHA-1 of the **app signing key** from the Play
   Console instead.
2. Open the [KOODAM project settings](https://console.firebase.google.com/project/koodam-5c95e/settings/general)
   in the Firebase console.
3. Under **Your apps**, choose the Android app `in.gigezee.app` (customer),
   then **Add fingerprint**. Paste the SHA-1 and save.
4. Do the same for `in.gigezee.partner` (partner). If it isn't listed, choose
   **Add app** → **Android**, enter that package name and the SHA-1, and
   choose **Register app**.

It can take a few minutes to start working. `android/app/google-services.json`
must be in place when the apps are built
([ANDROID-CRASH-REPORTS.md](ANDROID-CRASH-REPORTS.md)); it doesn't need
downloading again after adding a fingerprint, because the app only reads the
web client ID from it.

Every computer has its own `debug.keystore`. Copy one between them, or
register each.

## If it fails

- **"Google sign-in is not set up for this app yet"**: the fingerprint is
  missing in Firebase, or the APK was signed with a different key.
- **"Add a Google account in your phone settings first"**: the phone has no
  Google account.
