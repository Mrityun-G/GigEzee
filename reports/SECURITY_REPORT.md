# GigEzee security report

QA pass of 2 December 2026, organised by the OWASP Top 10 (2021).

**How it was tested**
- Code review of every router, plus a route inventory (200 routes; 13 public on purpose).
- Automated sweeps that call every route with no sign-in, as an unrelated customer, as an unrelated partner, and as a read-only Viewer.
- Firebase rules tests on the emulator.
- Read-only probes of the live services, using only the public key that ships in the app.

**What was not done**
- Nothing destructive or high-volume was sent to production.
- Nothing was written to production.

The bug IDs refer to `BUG_REPORT.md`.

## 1. Results by category

| OWASP | What was checked | Result |
|---|---|---|
| A01 Broken access control | All 187 private routes refuse a caller with no sign-in. Every `/admin` route refuses customers and partners. Every admin change refuses a Viewer before touching data. Every customer and partner route refuses an unrelated account. | **Found and fixed:** sync IDOR (BUG-01, P0), Firebase open to all signed-in users (BUG-04, P1), photo upload IDOR (BUG-05), Viewer editing profiles (BUG-06), diagnosis IDOR (BUG-11), partner phone harvesting (BUG-08). **Still open:** photos served by unguessable id (BUG-24, P3). |
| A02 Cryptographic failures | Verification codes, admin session tokens, evidence links, webhook signatures | Codes are salted HMAC-SHA256 and never stored or logged in plain text (a full database dump was checked). Session tokens are stored only as SHA-256. Evidence links are HMAC-signed and expire. Razorpay checkout and webhook signatures use constant-time comparison. |
| A03 Injection | SQL, XSS | All database access goes through the ORM or bound parameters; the `format('%I')` in migrations runs only on catalog names. There is no `dangerouslySetInnerHTML`, `innerHTML` or `eval` in `src/`. **Stored XSS found and fixed:** `javascript:` photo links (BUG-10, P1). |
| A04 Insecure design | Money and roles taken from the device | **Found and fixed:** the device set the bill and part prices (BUG-02, P0), and partners could self-rate (BUG-03). **Open:** unverified partners are bookable (BUG-15, P1 product decision); a refund can be self-approved (BUG-26). |
| A05 Security misconfiguration | Live Supabase RLS, grants, storage; CORS; error output | **Live:** RLS is on for every table, and anon reads 0 rows on all of them. **Found:** public anon upload into `profile-photos` (BUG-12, P1, SQL ready). A fresh database had 21 tables without RLS (BUG-20, P1, fixed). `/database-test` returned driver error text (BUG-13, fixed). CORS allows localhost on any port plus `ALLOWED_ORIGINS`, with credentials on. |
| A06 Vulnerable components | Dependencies | Not audited in this pass: `npm audit` and `pip-audit` were not run. Recommended. |
| A07 Identification and authentication | Firebase ID token check, staff identity | Tokens are verified with Google's keys, the audience and the issuer. The staff email comes from the signed token and must be verified. **Found and fixed:** sign-up accepted any role string (BUG-07). Real sign-in flows were not run against production (BLOCKED). |
| A08 Software and data integrity | Webhooks, ledger | Webhook HMAC is checked before parsing; event ids are unique (replays ignored). The ledger is append-only (a Postgres trigger, tested). **Found:** duplicate reviews (BUG-03). |
| A09 Logging and monitoring | Audit log, code logs, delivery log | Staff actions are audited. Verification codes never appear in logs or messages stored in the database. Delivery logs mask the destination. **Open:** the audit IP can be spoofed with `X-Forwarded-For` (BUG-23). |
| A10 SSRF | Server-side fetches | The server fetches only fixed hosts (Google certs, Razorpay, Supabase, Twilio). Photo links from devices are stored, never fetched. |

## 2. Brief-specific checks

| Check | Result |
|---|---|
| IDOR | Sweep over every route with path ids: one leak found (BUG-11) and fixed. The sync IDOR (BUG-01) used ids in the request body and was found by review. |
| Brute-forcing codes | 5 wrong tries lock the code; codes expire and are used once (marketplace suite). |
| Privilege escalation | Role can't be chosen at sign-up (BUG-07). Staff come only from `GIGEZEE_ADMIN_EMAILS` and `admin_staff`, with a verified email. Role overrides can never grant `staff`. |
| Unauthorized evidence access | Listing and upload are refused for anyone outside the job. Files are served only through signed, expiring links. |
| Insecure file uploads | Evidence: type taken from the bytes, size limits, never overwritten. Job photos: now checked by bytes (BUG-05). Avatars: type and size checked, but not by bytes (P3). |
| Payment webhook forgery | Bad signature refused and logged; forged checkout signature refused (marketplace suite). |
| Duplicate financial requests | Webhook replay ignored; a duplicate payment is flagged; the withdrawal row is locked against a double tap; a ledger line is posted once (unique `entry_ref`). |
| Secrets in the app bundle | Only the public Firebase config, the Supabase anon key and the Razorpay **test** key id are `VITE_` values. The service-role key, Razorpay secret and Firebase service account are backend-only and git-ignored (checked with `git check-ignore`). |
| Service-role key exposure | Not in `src/`, not in the build, not in git. |
| Rate limiting | Per-process, as before. Bypass on the public write route fixed (BUG-09). |
| Sensitive data in logs | Code texts are never stored; the sync warning added in this pass logs only order id, amounts and role. |
| CSRF | Not applicable to the API: authentication is a bearer token in a header, not a cookie. |

## 3. Live read-only probes (2 December 2026)

| Probe | Result |
|---|---|
| Supabase REST as anon: `HEAD` with a count on all 38 app tables | Marketplace tables 401; original tables 200 with **0 rows visible**. Nothing exposed. |
| Supabase Storage as anon | Bucket list empty; object listing returns nothing |
| Supabase `pg_policies` (read-only transaction) | `Allow profile photo uploads`: anon INSERT into `profile-photos` (BUG-12) |
| Firebase RTDB without sign-in: `/`, `orders`, `bookingRequests`, `chats`, `calls`, `orderVerifications` and more | 401 on every tree |
| Firebase RTDB as a signed-in stranger | Not probed live, because that needs creating a production account. Proven on the emulator with the repository's rules instead. Whether the deployed rules match the repository was not checked. |

## 4. Remaining security work, in order

1. Run `backend/migrations/002_storage_policies.sql` in Supabase (BUG-12).
2. Deploy the backend, run the partner-link backfill, release the app, then deploy the Firebase rules, in that order (FINAL_QA_REPORT §6).
3. Once every phone runs the update, set `rulesConfig/legacyClients` to `false` in Firebase.
4. Decide on unverified partners (BUG-15) and on refund approval by a second person (BUG-26).
5. Run `npm audit` and `pip-audit`.
