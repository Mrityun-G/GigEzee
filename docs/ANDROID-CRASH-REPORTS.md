# Crash reports for the Android apps (Firebase Crashlytics)

Crashlytics is free. It reports crashes and freezes of the member and
partner apps, and the JavaScript errors inside them. The websites don't
use it: their errors go to the admin console, as the apps' also do.

## Turn it on (once)

1. Open the [KOODAM project settings](https://console.firebase.google.com/project/koodam-5c95e/settings/general)
   in the Firebase console. It is the project the apps already sign in with.
2. Under **Your apps**, choose **Add app** → **Android**.
3. Android package name: `in.gigezee.app`. Leave the rest empty and
   choose **Register app**. Repeat for the partner app,
   `in.gigezee.partner`; the file you download last covers both.
4. **Download google-services.json**, then skip the console's remaining
   steps: the code already has them.
5. On the computer that builds the APKs, put the file at
   `android/app/google-services.json`. Git ignores it, so copy it to each
   computer that builds.
6. Run `npm install`, then `npm run apk`. It should print
   `Crash reports: on`. Without the file the apps still build and work,
   but report nothing to Crashlytics.

## Check it

Install the new app and open it once with internet on. Then open
**Crashlytics** in the Firebase console and choose the Android app.

To send a test crash, connect the phone by USB with USB debugging on,
open the app, open `chrome://inspect` in Chrome on the computer, choose
**inspect** under GigEzee, and run this in its console:

```js
Capacitor.nativePromise('FirebaseCrashlytics', 'crash', { message: 'Test crash' })
```

The app closes. Open it again: the report is sent on the next start and
shows in the console within about five minutes.

## Reading reports

- If `google-services.json` has no `in.gigezee.partner`, the partner app's
  reports arrive under the customer app. In a
  report's **Keys**, `app` says `member` or `partner`, and `screen` says
  where a JavaScript error happened.
- JavaScript errors are listed as **Non-fatals**. Their function names are
  shortened by the build.
- We add no account, name or phone number. The error's own text is sent
  as it is.
- When the apps go on Google Play, declare crash logs and diagnostics in
  the **Data safety** form.
