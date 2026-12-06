# GigEzee security audit (hardening pass, 3 December 2026)

Branch `qa/full-test-pass`, on top of the QA pass in `reports/` (commit `0b8aec0`). That pass fixed 15 bugs, including both P0s, and its findings are not repeated here unless this pass changed their status. This audit looked for what it missed:
- OWASP Top 10:2025 and ASVS 4 (levels 1 and 2) as the checklist;
- the whole backend, the two web apps and the Firebase rules;
- dependency scans with `npm audit` and `pip-audit`;
- a read-only look at the live Supabase metadata;
- a load test against the real API on a local Postgres.

**Severity:**
- **Critical:** exploitable now for money, data or account takeover at scale.
- **High:** a realistic attack or failure with serious impact.
- **Medium:** needs insider access, unusual conditions, or is a missing control.
- **Low:** hygiene.

**Status:**
- **Fixed:** code changed, with a test in `backend/tests/test_hardening.py` (`SEC-xx` blocks) or the evidence named.
- **Fixed on deploy:** applied automatically when this backend starts.
- **Manual:** needs a person (SQL, a secret, a decision).

No Critical issue was found. 24 findings: 10 High, 10 Medium, 4 Low.

## Summary

| ID | Sev | Area | Finding | Status |
|---|---|---|---|---|
| SEC-01 | High | Bookings / fraud | Any customer can plant "accepted", backdated bookings on any partner, and the sweeper then penalises and suspends that partner | Fixed |
| SEC-02 | High | Payments / fraud | Cash bills are taken from the live Firebase order, which the partner's phone can write, so a partner can under-report cash and cut GigEzee's commission | Fixed |
| SEC-03 | High | API / DoS | No request-size limit; unauthenticated routes read whole bodies into memory | Fixed |
| SEC-05 | High | Admin | No second factor for staff; one phished password opens refunds, payouts, raw tables and personal data | Fixed (switch on: manual) |
| SEC-15 | High | Stability | Under load the API queued work without limit and stopped answering `/health`; the first version of this pass's event log made it worse | Fixed |
| SEC-16 | High | Supply chain | `python-multipart` multipart DoS reachable without sign-in; PyJWT and requests advisories; `requirements.txt` pinned older than what was tested | Fixed |
| SEC-17 | High | Recovery | The JSON backup turns every file column (photos, ID documents, evidence) into text like `<memory at 0x…>`; there is no restore tool, and backups aren't encrypted | Fixed |
| SEC-18 | High | Supabase (live) | Anyone with the public key can upload any file, of any size, to the public `profile-photos` bucket (was BUG-12) | **Manual** |
| SEC-04 | Medium | API / abuse | Rate limits can be dodged with a made-up `X-Forwarded-For` or random bearer tokens; no tighter limits on payment, upload or code routes | Fixed |
| SEC-06 | Medium | Monitoring | Nothing records forged payments, forged webhooks, refused admin sign-ins, locked codes or probing | Fixed |
| SEC-07 | Medium | Payments | Every Pay tap opens a new Razorpay order, and paying an earlier one fails verification; Razorpay's raw error text reaches the customer | Fixed |
| SEC-08 | Medium | Uploads | Avatars, ID documents and diagnosis photos trust the declared type; reads are unbounded; client file names are stored as sent | Fixed |
| SEC-09 | Medium | Audit | The audit log's IP is the caller-chosen first `X-Forwarded-For` hop (was BUG-23) | Fixed |
| SEC-10 | Medium | Admin | The raw-table browser masks PINs, hashes and account numbers but still searches and sorts on them, so they can be read out | Fixed |
| SEC-11 | Medium | Refunds | Whoever raises a refund can approve it (was BUG-26) | Fixed (switch on: manual) |
| SEC-12 | Medium | Partners | Suspended partners can be booked through sync; unverified partners can take jobs (was BUG-15); no cap on booking floods | Fixed (verified-only: manual) |
| SEC-14 | Medium | Config | No start-up check; `GIGEZEE_SECRET_KEY` and `RAZORPAY_WEBHOOK_SECRET` are missing from the backend's settings | Fixed (check) / **Manual** (set them) |
| SEC-19 | Medium | Supabase (live) | 22 original tables still grant `anon` and `authenticated` SELECT, INSERT, UPDATE and DELETE; only RLS with no policies stops them | Fixed on deploy |
| SEC-13 | Medium | Headers | No security headers on API answers or the main web app; public API docs; crash answers lack CORS and a trace id | Fixed |
| SEC-20 | Low | Supabase | The ledger trigger function can be called by `anon` over `/rpc` | Fixed on deploy |
| SEC-21 | Low | Bookings | The legacy booking safety PIN uses Python's predictable `random` | Fixed |
| SEC-22 | Low | Supabase (live) | Unknown table `print_job_files` (0 rows, not in the code) in the live public schema | **Manual** (owner) |
| SEC-23 | Low | CORS | Any `localhost` port is an allowed origin in production | Fixed |
| SEC-24 | Low | Admin | Booking search ignores the booking ID (was BUG-18) | Fixed |

## High

### SEC-01: planted "accepted" bookings get partners penalised
- **Where:** `backend/app/routers/booking_sync.py` (`create_booking_record`, `apply_sync`) and `backend/app/escalations.py` (`sweep`).
- **Evidence:** read the code, then reproduced it in a test. A customer's `POST /bookings/sync` for a new order may name any partner (ids are on the home screen), set `booking_status: "ACCEPTED"` and put `scheduled_at` hours in the past. The booking was stored as ACCEPTED. Every 10 minutes, the sweeper penalises an ACCEPTED job more than 2 hours past its time: first a warning, then strikes. 3 strikes in 30 days suspend the partner for 7 days and take them offline. A partner's own sync of a backdated live order did the same.
- **Impact:** anyone with a customer account can take a competitor or any partner off the marketplace, and lower their search ranking, with four fake bookings.
- **Fix:**
  - A booking the customer records always starts as PENDING.
  - A customer's sync can't be first to set ACCEPTED, IN_PROGRESS or DECLINED; only the partner's own app reports those.
  - No device sync can date a booking more than 30 minutes in the past.
  - A suspended or deactivated partner can't be booked.
  - Each customer gets a per-hour booking cap (`max_bookings_per_hour`, 10), recorded as a security event when hit.
- **Test:** `test_hardening.py`, SEC-01 and SEC-12 (10 checks). Existing suites pass; two fixtures now have the partner's app report the accept, as the real app does.

### SEC-02: cash bills come from a device-writable place
- **Where:** `backend/app/routers/payment.py` (`record_cash_payment`).
- **Evidence:** the route read `totalAmount` and the approved parts from `orders/<id>` in Firebase. The rules let the order's partner write `totalAmount` (any number ≥ 0). It then overwrote the server's `booking.total_amount` with it and worked out the commission from it.
- **Impact:** a partner on a phone booking can set the bill to ₹1, collect the real amount in cash, and owe GigEzee almost no commission. The customer's receipt is also wrong.
- **Fix:**
  - The server's own bill (priced by the server at booking, plus the parts it recorded) is the only one used.
  - If the live order disagrees, the confirmation is refused (409, "wait for it to update") and recorded as `payment.cash_bill_mismatch`.
- **Test:** SEC-02 (5 checks).

### SEC-03: no request-size limit
- **Where:** `backend/app/main.py`; reads in `routers/payment.py` (webhook `await request.body()`), `routers/user.py`, `routers/partner.py` and `routers/speech.py` (`await file.read()` with no cap).
- **Impact:** one request with a body of a few GB, for example to the unauthenticated webhook, exhausts the memory of the single Render instance. Everyone is offline until it restarts.
- **Fix:** `backend/app/request_guard.py` refuses bodies over 2 MB (uploads 45 MB) with 413. It checks the declared length first, then counts bytes as they arrive. Every upload route now reads at most one byte past its own limit.
- **Test:** SEC-03, plus a 3 MB body sent to the real app on Postgres (413).

### SEC-05: no second factor for staff
- **Where:** `backend/app/routers/admin_core.py` (`/admin/session`).
- **Impact:** the portal can approve refunds, pay withdrawals, open ID documents and bank numbers, and browse raw tables. A staff member's phished Google or email password was enough.
- **Fix:** authenticator-app codes (TOTP, RFC 6238), in `backend/app/staff_mfa.py`:
  - secrets are encrypted at rest;
  - a code is never accepted twice;
  - 5 wrong codes lock code entry for 15 minutes;
  - every refusal is a security event;
  - a Super Admin can reset a lost authenticator, which ends that person's sessions and is audited;
  - setting `admin_mfa_required`: 0 optional, 1 Super Admins, 2 all staff;
  - portal screens for sign-in, set-up, the staff page and the in-app message.
- **Manual:** it is optional by default, so a deploy can't lock anyone out. Set up your own authenticator, then set the level to 1 or 2 (DEPLOYMENT_SECURITY_GUIDE §3).
- **Test:** SEC-05 (19 checks).

### SEC-15: the API fell over under load
**Evidence** (PERFORMANCE_REPORT.md): with the original settings, at 500 simulated users:
- requests waited up to 63 s;
- 37 answered 500 (`QueuePool limit … reached`);
- the server kept working on requests whose callers had given up long before.

At 1,000 users nothing succeeded, and for minutes afterwards **even `/health` timed out**. On Render, a failing health check gets the instance restarted mid-traffic.

The first version of this pass's event log wrote each event in the request's thread. Under load, that held worker threads and connections. One refused request took 235 s.

**Fixes:**
- **Load shedding:** above `GIGEZEE_MAX_INFLIGHT` (120) requests in progress, the API answers 503 with `Retry-After` at once.
- **Health checks:** `/health` is async and never queued; `/health/ready` reports busy or unreachable.
- **Event log:** written by one background thread from a bounded queue.
- **Database pool:** gives up after 10 s instead of 30; the pool and thread counts are configurable.
- **Home-screen query:** 217 ms → 78 ms with the same output (`routers/service.py`).

**Test:** SEC-15 (load shedding, 5 checks), and the second load test in PERFORMANCE_REPORT.md.

### SEC-16: vulnerable dependencies
**Python** (`pip-audit`, 33 advisories in 3 packages):
- **`python-multipart` 0.0.20:** 6 advisories. They include several denial-of-service bugs in multipart and form parsing; FastAPI parses the form before any sign-in check runs, so these are reachable without signing in.
- **`PyJWT` 2.13.0:** 15 advisories. Most need configurations the app doesn't use (it verifies RS256 only, against Google's certificates); one accepts non-base64url characters in signatures.
- **`requests` 2.31.0:** 3 advisories (CVE-2024-35195, CVE-2024-47081, CVE-2026-25645).

The local environment already had a newer `requests` (2.34.2), so tests ran on a different version from production's `requirements.txt`.

**Fix:** pinned `python-multipart==0.0.34`, `PyJWT==2.15.1`, `requests==2.34.2`. `pip-audit` now reports no known vulnerabilities.

**npm:** 15 → 7 advisories (critical 2 → 0) with `npm audit fix`, within the existing version ranges: Vite 6.4.6, websocket-driver, cross-spawn, and others. What's left (5 high, 2 moderate) never reaches users:
- `@grpc/grpc-js` comes through Firebase's Firestore, which the app never imports, and is Node-only.
- `tar`, `glob` and `minimatch` come through `@capacitor/cli`, which runs only on the developer's machine for APK builds.

Fixing them needs Firebase 13 and Capacitor 9 (major upgrades); see the residual risks in SECURITY_IMPLEMENTATION_REPORT.md.

### SEC-17: backups could not be restored
- **Where:** `backend/scripts/backup_database.py`.
- **Evidence:** the JSON format wrote rows with `json.dumps(default=str)`. psycopg2 returns `bytea` as `memoryview`, so every photo, ID document, diagnosis photo and evidence file became the text `<memory at 0x…>`. Shown on the local database in BACKUP_AND_RECOVERY_GUIDE §5. There was no restore tool, nothing checked a restore, and backups were plain gzip.
- **Fix:**
  - files are written as base64;
  - row counts are stored with every backup;
  - optional AES-256-GCM encryption with a separate key (`GIGEZEE_BACKUP_KEY`, `scripts/backup_crypto.py`);
  - a new `scripts/restore_database.py` loads either format into an empty database, refuses to write to a non-local host unless the host is typed, and fails unless every table's row count matches.
- **Test:** full backup → restore → verify, both formats, in BACKUP_AND_RECOVERY_GUIDE §5.

### SEC-18: public uploads to `profile-photos` (live, manual)
- **Evidence (read-only, 3 Dec):** `pg_policies` still has `Allow profile photo uploads` (role `anon`, INSERT). `storage.buckets` shows `profile-photos` is public with no size or type limit.
- **Impact:** anyone can host files (malware, phishing pages) on GigEzee's Supabase domain, and fill the storage quota.
- **Fix ready:** run `backend/migrations/002_storage_policies.sql` in the Supabase SQL editor. The app uploads avatars through the backend, which since SEC-08 checks the bytes, so nothing depends on the anon policy.

## Medium

### SEC-04: rate limits could be dodged
- **Where:** `backend/app/rate_limit.py`.
- **Evidence:**
  - Signed-out callers were counted by the first `X-Forwarded-For` entry, which the caller writes.
  - A random `Authorization: Bearer …` header bought a fresh per-token allowance, even on routes that ignore sign-in.
  - Payment, upload and code-check routes shared the general 90 writes a minute.
- **Fix:**
  - Every request also counts against a per-address ceiling (`GIGEZEE_RATE_IP`, 3000/min), using the address Render's proxy saw.
  - New per-user groups: payments 20/min, uploads 30/min, code checks and two-step codes 15/min, the webhook 300/min by address, signed-out reads 600/min by address.
  - Limits reached are security events.
  - The limiter is now pure ASGI, which is cheaper.
- **Limit:** the counters live in process memory, so this holds only while GigEzee runs one instance (DEPLOYMENT_SECURITY_GUIDE §6).
- **Test:** SEC-04 (6 checks).

### SEC-06: no detection
A new `security_events` table (RLS on, server-only) and a portal page (Security Events, needs the `audit` permission) record:
- forged payment confirmations and forged webhooks;
- payment amount or order mismatches;
- cash-bill mismatches;
- refused admin sign-ins;
- admin sign-ins from a new address (the sign-in alert);
- wrong or locked two-step codes, and two-step changes;
- locked booking codes;
- booking floods;
- rate limits reached;
- oversized bodies;
- server overload;
- bursts of 20+ refused (401 or 403) requests from one address in 5 minutes.

How events are kept:
- **No secrets:** keys that look like a token, password, code or signature are dropped.
- **Throttled:** at most 10 rows a minute per type and source, and 120 a minute in total.
- **Logged:** each event also writes a `SECURITY_EVENT` log line for log-based alerts.
- **Never bans:** they are for review.

**Test:** SEC-06 (9 checks).

### SEC-07: payment orders
- **Where:** `backend/app/routers/payment.py`, `backend/app/razorpay_client.py`.
- **Fix:**
  - `create-order` reuses an open order for the same bill.
  - `verify` accepts any order of the same booking (the amount is still checked against Razorpay), and records a forged signature, a swapped order or a wrong amount as a security event.
  - Razorpay's non-JSON error text goes to the log, not the customer.
- **Test:** SEC-07 (8 checks), plus the existing marketplace payment tests (192 checks).

### SEC-08: uploads checked by their bytes
- **Where:** `routers/user.py` (avatar), `routers/partner.py` (ID and police documents), `routers/diagnosis.py`, `routers/speech.py`, and the new `backend/app/file_checks.py`.
- **Fix:**
  - The type is read from the file's first bytes (JPEG, PNG, WebP, PDF) and must match the label; that type is what gets stored.
  - Reads stop one byte past each limit.
  - File names lose folders and odd characters (`../../etc/aadhaar.pdf` → `aadhaar.pdf`).
  - The `nosniff` header is on every answer.
- Job photos and evidence already did this (QA pass).
- **Test:** SEC-08 (7 checks).

### SEC-09: spoofable audit IP
`authz.client_ip` now uses the trusted-proxy rule from the rate limiter. Test: SEC-09.

### SEC-10: masked columns leaked through search and sort
- **Where:** `backend/app/routers/admin_insight.py`.
- **Evidence:** `bookings.safety_pin`, `partner_withdrawals.account_number` and `*_hash` columns were shown as `••••`. But `?q=4821` matched on them, and `?sort=` ordered by them, so a staff member with the `database` permission could recover them.
- **Fix:** masked, last-four, `*_hash`, `salt` and `*_encrypted` columns are never searched or sorted.
- **Test:** SEC-10 (4 checks).

### SEC-11: self-approved refunds
- **Fix:** with setting `refund_second_approver` on, whoever raised a refund can't approve it.
- **Default:** off, so a one-person finance team isn't blocked. Turn it on once two people can approve.
- **Test:** SEC-11.

### SEC-12: who can be booked
- **Already fixed:** `can_take_bookings` is now checked when a customer's own sync creates a booking (see SEC-01).
- **New setting `require_verified_partner`** (default off): only partners with an approved ID check are listed or bookable. It's off because 19 of 20 live partners hadn't submitted ID on 2 Dec; enforcing it now would empty the marketplace (BUG-15).
- **Test:** SEC-12.

### SEC-14: start-up configuration
`config.configuration_problems()` runs before anything touches the database.
- With `GIGEZEE_ENV=production`, the server refuses to start if any of these is missing: the database, the Firebase project, the Razorpay keys, `RAZORPAY_WEBHOOK_SECRET`, a 32+ character `GIGEZEE_SECRET_KEY`, or `ALLOWED_ORIGINS`.
- It warns about a test-mode Razorpay key, fake AI, missing owners and a missing Firebase service account.
- Messages name settings, never values.

The local `backend/.env` is missing `GIGEZEE_SECRET_KEY` and `RAZORPAY_WEBHOOK_SECRET`; whether Render's environment has them couldn't be checked from here. Test: SEC-14.

### SEC-19: live table grants (fixed on deploy)
**Evidence (read-only):**
- All 39 live tables have RLS on and no policies, so the public key reads nothing.
- But the 22 original tables still grant `anon` and `authenticated` full rights.
- The QA pass's `004_integrity.sql` revokes these at backend start; it hasn't run on live yet, because the live backend is older.
- Every live table is owned by the role the backend connects as, so the migration will succeed there.

### SEC-13: headers
**API** (`request_guard.py`):
- headers on every answer: `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`;
- a no-op CSP on JSON;
- `Cache-Control: no-store` on signed-in answers;
- HSTS over https;
- an `X-Request-ID` on every answer;
- unexpected errors answer a plain 500 with the request id, never the error text, and pass through CORS so the app can show them;
- `/docs` and `/openapi.json` are off in production.

**Web app** (`vercel.json`):
- `nosniff`, no framing, HSTS;
- camera, microphone and location limited to the app itself;
- `frame-ancestors 'none'; object-src 'none'; base-uri 'self'`.

A full script CSP is left for later (DEPLOYMENT_SECURITY_GUIDE §5). Test: SEC-13.

## Low

- **SEC-20:** `004_integrity.sql` revokes EXECUTE on `gigezee_ledger_is_append_only()` from `PUBLIC`, `anon` and `authenticated`. The trigger still fires (triggers don't need EXECUTE).
- **SEC-21:** `routers/booking.py` uses `secrets.randbelow`. Phone bookings already used `SystemRandom`, and server-issued codes use `secrets`.
- **SEC-22:** `print_job_files` is owned by the app's role, has RLS on and 0 rows, and appears nowhere in the code. Probably left over from another project. Decide whether to drop it; this pass didn't touch it.
- **SEC-23:** the any-port `localhost` origin rule only applies outside production. The Android app's `http://localhost` and `https://localhost` stay allowed.
- **SEC-24:** a pasted booking UUID finds its booking in the admin portal.

## Checked and found sound

| Area | Result |
|---|---|
| SQL injection | All queries go through the ORM or bound parameters. The raw-table browser picks tables from the database's own list; migrations use `format('%I')` on catalog names only. |
| XSS | No `dangerouslySetInnerHTML`, `innerHTML` or `eval` in `src/`. Photo links are filtered (QA BUG-10). JSON answers now carry a CSP. |
| CSRF | Not applicable: sign-in is a bearer token in a header, never a cookie. |
| SSRF | The server only fetches fixed hosts: Google certificates, Razorpay, Supabase, Twilio, Gnani and Anthropic. |
| Secrets in the frontend | Only `VITE_` public values (Firebase config, Supabase anon key, Razorpay test key id). No service-role key, Razorpay secret or service account in `src/`, `dist/` or git history (checked on 3 Dec). |
| Sign-in tokens | Firebase ID tokens are verified with Google's keys, audience, issuer, expiry and RS256 only. Staff need a verified email. |
| Admin sessions | The server stores only the SHA-256 of each token; sessions have idle and absolute timeouts and can be revoked. |
| Verification codes | Salted HMAC; 5 tries; expiring; single use. Locks are now also security events. |
| Payment verification | HMAC signature with constant-time compare, then the amount is confirmed with Razorpay; webhook HMAC and replay protection; append-only ledger. |
| Access control | The QA pass's route-wide sweeps still pass (53 checks), including a Viewer sweep extended to the new routes. |
