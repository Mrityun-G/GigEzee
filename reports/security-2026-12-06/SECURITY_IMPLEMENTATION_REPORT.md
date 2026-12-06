# Security implementation report (6 December 2026)

Every change made on branch `security/audit-2026-12-06`, why, how it was checked, and how to undo it.
- No feature was removed and no data was touched.
- Nothing was deployed.

| # | File | Change | Finding |
|---|---|---|---|
| 1 | `firebase/database.rules.json` | New `liveLocations` tree; chat messages append-only with sender checks; header comment updated | SA-01, SA-02 |
| 2 | `firebase/storage.rules` | Job photos and chat videos: upload-only, single-file reads, photo types limited | SA-03 |
| 3 | `src/context/AppContext.jsx` | Live GPS sends `null` instead of `NaN` for heading and speed | FB-01 (with SA-01) |
| 4 | `vite.config.js`, `vite.admin.config.js` | Production builds drop `console.log`, `console.info` and `console.debug` | SA-04 |
| 5 | `package.json`, `package-lock.json` | `overrides`: `@grpc/grpc-js` `^1.14.7` | SA-05 |
| 6 | `backend/migrations/003_marketplace.sql` | `SET search_path = ''` on the ledger trigger function | SA-06 |
| 7 | `firebase/rules.test.cjs` | 22 new checks (54 → 76); the two old chat checks now use the message shape the app really writes | tests |
| 8 | `firebase/storage.test.cjs` (new) | 18 checks for the Storage rules | tests |
| 9 | `firebase.json`, `package.json` (`test:rules`) | Storage emulator on port 9199; `npm run test:rules` runs both rule suites | tests |
| 10 | `reports/security-2026-12-06/` | These reports | docs |

## 1. Realtime Database rules

**Chats.** The conversation-level `.write` was removed. Writing now happens one message at a time:

```
chats/$orderKey/messages/$messageId
  .write    signed in, the message doesn't exist yet, it isn't a delete,
            and the writer is on the order (or it's an old-app order)
  .validate has sender and ts; sender 'member' only for the order's
            customerUid, 'partner' only for its partner owner
            (either, on an old-app order)
  fields    sender, ts, time, text, type, videoUrl, videoType, size,
            callResult, durationSec; anything else refused
```

**Live GPS.** A new tree:

```
liveLocations/$orderKey
  .read     the order's customer or partner (or anyone signed in, on an
            old-app order while rulesConfig/legacyClients isn't false)
  .write    the order's partner owner (same old-app exception)
  .validate lat, lng, updatedAt required; lat -90..90, lng -180..180,
            heading 0..360, speed 0..1000; anything else refused
```

**Compatibility.**
- Every write in the app (`sendChatMessage`, `sendChatVideo`, the call note in `VideoCall.jsx`, `startLiveLocationSharing`) and in the October 2026 build was matched field by field.
- The admin portal reads chats with the service account, which the rules don't apply to.

**Rollback:** redeploy the previous file from git, or use the Firebase console's rules history.

## 2. Storage rules

```
repairPhotos/{orderId}/{photo=**}
  allow get:    signed in
  allow create: signed in, nothing at that path yet,
                image/(jpeg|png|webp), < 5 MB
chatVideos/{orderKey}/{video=**}
  allow get:    signed in
  allow create: signed in, nothing at that path yet, video/*, < 50 MB
```

**Compatibility.** The app names each upload with a timestamp, never overwrites, deletes or lists, and fetches its download link right after uploading, which `get` allows.

**Rollback:** redeploy the previous file.

## 3. Live GPS sends no `NaN`

`AppContext.jsx:1337`:

```js
heading: Number.isFinite(heading) ? heading : null,
speed: Number.isFinite(speed) ? speed : null,
```

**Why:** phones report `heading` as `NaN` when not moving. Firebase's SDK throws on `NaN`, so a partner waiting at a junction stopped sharing their position.

**Verified:** the emulator test "also when standing still" writes `null` for both and passes.

## 4. Debug logging out of production builds

Both Vite configs became a function of `command`. For `vite build` they set `esbuild.pure` to `console.log`, `console.info` and `console.debug`, so the minifier removes those calls. `vite` (dev) is unchanged.

**Verified:**
- both builds succeed;
- both bundles contain 0 `console.log` and `console.debug` calls;
- `console.warn` and `console.error` remain.

**Rollback:** remove the `esbuild` line.

## 5. `@grpc/grpc-js` override

```json
"overrides": { "@grpc/grpc-js": "^1.14.7" }
```

**Why:** Firestore (bundled with Firebase, unused by the app) pins `grpc-js ~1.9.0`, which has two advisories.

**Verified:**
- `npm ls` shows 1.14.7;
- `npm audit` went from 7 issues to 3;
- the build and all suites pass.

**Rollback:** remove the `overrides` block and run `npm install`.

## 6. Ledger function `search_path`

`$$ LANGUAGE plpgsql SET search_path = '';`. It is applied by the next backend start, because the file is re-run on every start.

**Verified on Postgres:**
- 192/192 marketplace tests;
- the setting is stored;
- the trigger still refuses `UPDATE` and `DELETE`.

**Rollback:** remove the clause.

## What was deliberately not changed

| Item | Why not |
|---|---|
| Forcing server codes for every order (SA-07) | Would stop phones on old builds mid-job. It is a switch for the owner once old builds are gone |
| Turning `legacyClients` off | Same reason |
| Untracking `apks/` and `.idea/` (SA-09) | The APKs may be how testers install the app; the owner's call |
| Forcing `tar` 8 in the Capacitor CLI (SA-10) | Might break APK builds, which can't be tested here |
| A strict script CSP for the web app (SA-11) | Could break Razorpay checkout or Google sign-in without a staged roll-out |
| Removing `/database-test` | Reveals nothing; removing a working route needs a reason |
