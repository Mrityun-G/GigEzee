# File upload security report (6 December 2026)

Files reach GigEzee in two ways: through the backend, which stores them in Postgres or private Supabase Storage, and straight from the apps into Firebase Storage.

## 1. Uploads through the backend

`app/file_checks.py` reads at most one byte more than the size limit and looks at the file's first bytes. It only accepts JPEG, PNG, WebP or PDF, and only where the route allows that type. Evidence has its own check of the same kind, which also recognises videos (`app/evidence_store.py`). The claimed type must match the bytes, and the stored type is the one found in the bytes. Display names are cleaned by `safe_file_name()` (no folders or control characters, 120 characters at most).

| Upload | Route | Types | Limit | Checked by bytes | Who may upload |
|---|---|---|---|---|---|
| Job photos | `POST /photos` | JPEG, PNG, WebP | 3 MB | Yes (`routers/photo.py`) | The booking's customer or partner |
| Diagnosis photos | `POST /diagnosis` | JPEG, PNG, WebP | 5 MB | Yes (`read_checked`) | Signed-in user (Firebase token) |
| Avatars, ID documents | `routers/user.py`, `routers/partner.py` | images, PDF | per route | Yes (`read_checked`, SEC-08) | The account owner |
| Service evidence | `upload_evidence` in `routers/jobs.py` | images; MP4, WebM, QuickTime | 40 MB | Yes (`evidence_store.sniff`) | People on the job |

**Serving:**
- Photos are served by random UUID4 with `X-Content-Type-Options: nosniff`.
- Evidence is served only through HMAC-signed links that expire in minutes.
- `app/request_guard.py` adds `nosniff` to every answer, so a browser always treats a stored photo as the image type it was stored with and never as a page. The strict CSP (`default-src 'none'`) is added to JSON answers only.

Checked today: the stored type for job photos is limited to the three image types *and* must match the file's first bytes. No upload route trusts the client's type on its own. **No change needed.**

## 2. Uploads straight to Firebase Storage

| Folder | Used by | Before this audit | After |
|---|---|---|---|
| `partnerDocuments/<uid>/` | not used by the current app | owner only; image or PDF < 5 MB | unchanged |
| `repairPhotos/<order>/` | fallback when the backend photo upload fails (`src/lib/repairPhoto.js`) | any signed-in user could **overwrite** a file; any `image/*` including **SVG**; folders **listable** | upload-only (no overwrite); JPEG, PNG or WebP; one file at a time, no listing |
| `chatVideos/<order>/` | chat video clips (`src/lib/chatVideo.js`) | overwrite and listing as above | upload-only; video < 50 MB; no listing |

This is SA-03 in `VULNERABILITY_REPORT.md`. Firebase Storage rules can only check what the request *claims* the type is, not the bytes. Limiting photos to JPEG, PNG and WebP keeps out SVG, the one image type that can run a script.

**Tests:** `firebase/storage.test.cjs` runs 18 checks on the Storage emulator; all pass. Five of them fail against the old rules:
- a second account overwrites a job photo;
- the same for a chat video;
- an SVG upload;
- listing an order's photos;
- listing an order's videos.

## 3. Supabase Storage

| Bucket | Status |
|---|---|
| `gigezee-evidence` | Private; a restrictive policy refuses the browser roles; created by the backend (`migrations/003_marketplace.sql`) |
| `profile-photos` | Public read. The old policy let anyone with the public key upload any file of any size. `migrations/002_storage_policies.sql` replaces it, but it has **not been run on the live project yet** (SEC-18, manual) |

## 4. Recommendations

- Run `migrations/002_storage_policies.sql` in the Supabase SQL editor (SEC-18).
- Deploy the new Storage rules after this branch is merged: `npx firebase-tools@13 deploy --only storage --project koodam-5c95e`.
- `partnerDocuments/` isn't used by the current app. If it stays unused, its rule could be removed later. It is owner-only, so it does no harm.
