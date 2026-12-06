# API security report (6 December 2026)

The backend is one FastAPI service, `koodam-api` on Render (https://koodam-api.onrender.com). This report covers the route inventory, which routes are public and why, and the protections every request passes through.

## 1. Route inventory

The inventory comes from parsing the source (`app/main.py` and the 29 modules in `app/routers/`), not from importing the app. Importing `app.main` runs migrations against whatever `DATABASE_URL` points at, which on this machine is the live database.

| | Count |
|---|---|
| Routes | **210** |
| Need a signed-in user or staff | **193** |
| Public | **17**, each reviewed below |

How the 193 check the caller (a route can use more than one):

| Dependency | Routes | What it checks |
|---|---|---|
| `require_admin` | 61 | A staff session (SHA-256-stored token, idle and absolute timeouts, revocable), plus 2FA when switched on |
| `require_permission(...)` | 52 | A staff role with that permission (Viewer, Support, Finance, Super Admin and so on) |
| `require_user` | 48 | A Firebase ID token (Google's keys, audience, issuer, expiry, RS256) mapped to a GigEzee user |
| `current_firebase_uid` | 28 | A Firebase ID token only (used for first sign-up and sync) |
| `current_firebase_claims` | 4 | A Firebase ID token, with the email-verified claim |

Ownership is checked inside each handler: a customer or partner only reaches their own bookings. `backend/tests/test_security_regressions.py` calls every private route four ways (no sign-in, an unrelated customer, an unrelated partner, a read-only Viewer); its 53 checks passed today.

## 2. The 17 public routes

| Route | Why it is public | Verdict |
|---|---|---|
| `GET /` | Name and version | OK |
| `GET /health` | Render health check | OK |
| `GET /health/ready` | Readiness (database reachable) | OK |
| `GET /database-test` | Says only "connected" or "connection failed"; the driver's error goes to the server log, not the caller | OK. Could be removed later; it reveals nothing |
| `GET /config` | App settings the apps read before sign-in (fees, switches) | OK, no secrets |
| `GET /content` | App text | OK |
| `POST /client-errors` | The apps report crashes before or without sign-in | OK: every field is length-capped, and requests are rate-limited per address (`app/rate_limit.py`) |
| `GET /diagnosis/available` | Whether AI diagnosis is on | OK |
| `GET /diagnosis/{id}/photo` | Shown in `<img>` tags, which can't send a sign-in header; the id is a random UUID4 | OK: the stored type is the one found in the file's bytes (`app/file_checks.py`) |
| `GET /photos/{id}` | Same, for job photos | OK: only JPEG, PNG or WebP, checked against the bytes on upload (`routers/photo.py`) |
| `GET /evidence/{id}/file` | Evidence files for staff and the two parties | OK: HMAC-signed link that expires in minutes |
| `GET /complaint-categories` | Complaint reasons for the form | OK |
| `POST /ivr/twilio` | Twilio's phone-booking webhook | OK: Twilio's signature is checked first; 503 if phone booking isn't set up |
| `POST /payments/webhook` | Razorpay's webhook | OK: HMAC checked before parsing; replays ignored; 503 without a secret |
| `GET /services` and `GET /services/{id}` | Service catalogue | OK |
| `GET /speech/available` | Whether speech-to-text is on | OK |

No public route returns personal data except the two photo routes. Those need a 122-bit random id, which only the people on the booking ever see.

## 3. What every request passes through

All of this was built in the hardening pass (`reports/hardening/SECURITY_AUDIT.md`) and is covered by `backend/tests/test_hardening.py`, which passed 108/108 today.

| Control | Where |
|---|---|
| Body size limit and concurrency cap | `app/request_guard.py` |
| Rate limits per signed-in user and per address; tighter limits on sign-in, payment, upload and code routes; forged `X-Forwarded-For` ignored | `app/rate_limit.py` |
| Security events (forged webhooks, refused staff sign-ins, code locks, probing) | `app/security_events.py`, admin portal → Security |
| CORS: only `ALLOWED_ORIGINS` plus the Android app's `http(s)://localhost` (any-port localhost only outside production) | `app/main.py` |
| `/docs` hidden in production | `app/main.py` |
| Start-up refuses to run in production without the required secrets | `app/config.py` |

### Response headers on the live API

Checked today with a read-only `GET /health`:

| Header | Value |
|---|---|
| `Content-Security-Policy` | `default-src 'none'; frame-ancestors 'none'` |
| `Strict-Transport-Security` | `max-age=63072000; includeSubDomains` |
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` |
| `Referrer-Policy` | `no-referrer` |
| `X-Permitted-Cross-Domain-Policies` | `none` |
| `X-Request-Id` | Present, to match logs to reports |

The admin portal (https://gigezee-admin-portal.vercel.app) sends HSTS, `nosniff`, `X-Frame-Options: DENY`, `X-Robots-Tag`, `Permissions-Policy` and `Cache-Control: no-store`. The customer app's CSP is the weak spot (SA-11).

## 4. OWASP API Top 10 (2023)

| Risk | Result |
|---|---|
| API1 Object-level authorization | Ownership checked in every handler with an id; the route-wide sweeps pass (53 checks) |
| API2 Authentication | Firebase ID tokens fully verified; staff need a verified email and an allow-listed address; staff 2FA is available (switch on: manual) |
| API3 Object property authorization | The bill, part prices and payment status come from the server, not the device (QA BUG-02 and SEC-02) |
| API4 Resource consumption | Body limit, concurrency cap, rate limits, upload size caps |
| API5 Function-level authorization | Every `/admin` route needs a permission; a Viewer is refused on every change (sweep) |
| API6 Sensitive business flows | One Razorpay order per bill; verification codes are 5 tries, expiring and single use; booking floods capped |
| API7 SSRF | The server fetches only fixed hosts (Google certificates, Razorpay, Supabase, Twilio, Gnani, Anthropic); links from devices are stored, never fetched |
| API8 Misconfiguration | Headers above; production start-up check; CORS allow-list |
| API9 Inventory | 210 routes listed above; no old versions served |
| API10 Unsafe third-party data | Razorpay and Twilio payloads are trusted only after their signatures check out; Razorpay amounts are re-read from Razorpay |

## 5. Found today

Nothing new in the API itself. The findings of this audit are in the Firebase rules, Storage rules, build settings and dependencies (`VULNERABILITY_REPORT.md`).
