# Android Application Test Report — GigEzee

**Source:** Source inspection of `android/`, `capacitor.config.json`, `src/lib/videoCall.js`, `src/components/VoiceAssistant.jsx`, `reports/SECURITY_CONFIGURATION_GUIDE.md`, `reports/security-2026-12-06/VULNERABILITY_REPORT.md`  
**Mode:** READ-ONLY source inspection — device-level testing NOT performed (no Android SDK/emulator available in this environment)

---

## 1. Android Application Overview

| Component | Detail |
|-----------|--------|
| Wrapper | Capacitor 8 (WebView wrapping React web app) |
| Config | `capacitor.config.json` — bundle ID `in.gigezee.app` |
| Build command | `npm run apk` |
| Web bundle | Built by Vite (`npm run build`) |
| Deploy location | `apks/gigezee-member.apk` and `apks/gigezee-partner.apk` (committed to public repo — SA-09) |
| Build date of committed APKs | 20 October 2026 |

---

## 2. Android Build & Installation

| Check | Result | Evidence |
|-------|--------|----------|
| Capacitor config present | PASS | `capacitor.config.json` |
| Bundle ID | `in.gigezee.app` | Corrected from `com.example.app` (Play Console rejection fixed) |
| APK build script | `tools/build-apks.mjs` | Source present |
| Committed APKs exist | `apks/gigezee-member.apk`, `apks/gigezee-partner.apk` | Tracked in public repo |
| APK rebuild from current main | NOT DONE | APKs are from Oct 2026, not current code |
| Android SDK / emulator available | NOT AVAILABLE | Device-level testing NOT possible in this environment |

**Android build status:** Source inspected; APKs not rebuilt from current code; device testing NOT performed.

---

## 3. Android Security Checks

| Check | Result | Evidence |
|-------|--------|----------|
| `android:usesCleartextTraffic="false"` | ENFORCED | `SECURITY_CONFIGURATION_GUIDE.md` §Network Security |
| Network Security Config | `res/xml/network_security_config.xml` | Referenced in guide |
| Allowed domains | `api.gigezee.in`, `gigezee.in`, `koodam-api.onrender.com` | Guide |
| Debug builds allow localhost/10.0.2.2 | Yes | Guide |
| Cleartext HTTP | Blocked in production | `usesCleartextTraffic="false"` |
| Exported components | Not inspected | Requires AndroidManifest.xml review |
| Backup exposure | Not inspected | Requires AndroidManifest.xml review |
| Certificate validation | Not inspected | Requires native code review |
| Sensitive data in plaintext | Not inspected | Requires device-level forensic analysis |
| Exposed API secrets | PASS (in source) | Only public Firebase/Supabase/Razorpay key IDs are `VITE_` |
| Insecure WebView settings | Not inspected | Requires Capacitor/WebView config review |
| Unsafe JavaScript bridges | Not inspected | Requires native code review |
| Debug configuration | Not inspected | Requires build variant review |

---

## 4. Android Features

| Feature | Source Location | Status |
|---------|----------------|--------|
| Customer portal | WebView → `https://koodam-app.vercel.app` | Wrapped web app |
| Partner portal | WebView → `https://koodam-app.vercel.app/partner` | Wrapped web app |
| Login / Signup | Web app screens | Wrapped |
| Navigation | Web app router | Wrapped |
| API connectivity | `VITE_BACKEND_URL` (from `.env.production`) | Points to `https://koodam-api.onrender.com` |
| Session persistence | Web app local storage + Firebase | Wrapped |
| GPS permissions | Capacitor geolocation | Not inspected natively |
| Camera permissions | Capacitor camera | Not inspected natively |
| Photo upload | Web app file input | Wrapped |
| File access | Capacitor filesystem | Not inspected natively |
| Notifications | Web app push (FCM not implemented) | FCM missing (BUG-27) |
| Deep links | Not implemented | — |
| Back navigation | Web app history | Wrapped |
| Network interruption | Web app offline handling | `src/screens/OfflineModeScreen.jsx` |
| Offline behaviour | Web app offline mode | `OfflineModeScreen` exists |
| App restart | Web app reload | Wrapped |
| Logout | Web app auth | Wrapped |

---

## 5. Android Voice Input (Gnani Speech-to-Text)

| Check | Result |
|-------|--------|
| Gnani API key configured | NOT SET (`GNANI_API_KEY` unset) |
| Voice input fallback | Falls back to typing (per `backend/.env.example` comment) |
| Android WebView SpeechRecognition | Not available (per docs) — Gnani needed for voice |
| `src/components/VoiceAssistant.jsx` | Present — reads `VITE_TURN_URLS` etc. |

**Voice status:** Not configured; falls back to typing.

---

## 6. Android Video Calls (TURN)

| Check | Result |
|-------|--------|
| TURN configured | NO — `VITE_TURN_URLS` unset in live bundle |
| Credential in app | NOT SHIPPED (SA-12 Info) |
| Recommendation | If TURN added, backend should issue short-lived credentials |

---

## 7. Android Open Issues

| ID | Severity | Description |
|----|----------|-------------|
| SA-09 | Low | Old APKs in public repository; old builds use insecure code paths |
| Device-level testing | — | NOT performed (no Android SDK/emulator) |
| APK rebuild | — | Committed APKs from Oct 2026, not current code |
| Native security (Manifest, exported components, backup) | — | Not inspected natively |
| Voice input (Gnani) | — | Not configured |
| Push notifications (FCM) | P2 | Not implemented (BUG-27) |

---

## 8. Android Verdict

**Classification: SOURCE INSPECTED; DEVICE-LEVEL TESTING NOT PERFORMED**

- Capacitor 8 wrapper with correct bundle ID (`in.gigezee.app`).
- Network security config enforces cleartext traffic blocking.
- No secrets in app bundle (verified: 0 matches in APKs).
- Committed APKs are outdated (Oct 2026) and tracked in public repo (SA-09).
- **Cannot verify:** native Android security, camera/GPS permissions, device crash behavior, offline behavior on real devices.
- FCM push notifications not implemented.

**Blocker for Android:** Device-level testing required before Play Store release; APKs must be rebuilt from current `main`.
