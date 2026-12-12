# Backend API Test Report — GigEzee

**Source:** `reports/API_TEST_REPORT.md`, `reports/SECURITY_REPORT.md`, `reports/security-2026-12-06/API_SECURITY_REPORT.md`, `reports/TEST_CASES.md` (Section 11)  
**Mode:** READ-ONLY — source inspection + automated test results from QA pass 2 December 2026  
**Load / concurrency / production database failure:** NOT TESTED (no isolated environment)

---

## 1. Route Inventory

| Metric | Count |
|--------|-------|
| Total routes | 210 |
| Routes needing signed-in user or staff | 193 |
| Public routes (reviewed) | 17 |
| Routers | 29 |

### Authentication Dependencies

| Dependency | Routes | What it checks |
|------------|--------|----------------|
| `require_admin` | 61 | Staff session (SHA-256 token, idle/absolute timeouts, revocable) + 2FA when switched on |
| `require_permission(...)` | 52 | Staff role with that permission |
| `require_user` | 48 | Firebase ID token (Google keys, audience, issuer, expiry, RS256) |
| `current_firebase_uid` | 28 | Firebase ID token only |
| `current_firebase_claims` | 4 | Firebase ID token + email-verified claim |

---

## 2. The 17 Public Routes

| Route | Purpose | Verdict |
|-------|---------|---------|
| `GET /` | Name and version | OK |
| `GET /health` | Render health check | OK |
| `GET /health/ready` | Readiness (database reachable) | OK |
| `GET /database-test` | Connection status only; driver error to log, not caller | OK (BUG-13 fixed) |
| `GET /config` | App settings before sign-in (fees, switches) | OK, no secrets |
| `GET /content` | App text | OK |
| `POST /client-errors` | Crash reports (pre/sign-in) | OK: length-capped, rate-limited per address |
| `GET /diagnosis/available` | AI diagnosis availability | OK |
| `GET /diagnosis/{id}/photo` | Image tag source; random UUID4 id | OK: type checked against file bytes |
| `GET /photos/{id}` | Job photo image tag | OK: JPEG/PNG/WebP checked against bytes |
| `GET /evidence/{id}/file` | Evidence files for staff and parties | OK: HMAC-signed, expiring link |
| `GET /complaint-categories` | Complaint reasons | OK |
| `POST /ivr/twilio` | Twilio phone-booking webhook | OK: Twilio signature checked first |
| `POST /payments/webhook` | Razorpay webhook | OK: HMAC before parsing, replays ignored, 503 without secret |
| `GET /services` | Service catalogue | OK |
| `GET /services/{id}` | Service detail | OK |
| `GET /speech/available` | Speech-to-text availability | OK |

**No public route returns personal data** except the two photo routes, which need a 122-bit random UUID4 id.

---

## 3. Request Pipeline Controls

| Control | Location | Coverage |
|---------|----------|----------|
| Body size limit + concurrency cap | `app/request_guard.py` | All requests |
| Rate limits per user and per address | `app/rate_limit.py` | All routes; tighter on sign-in/payment/upload/code |
| Forged `X-Forwarded-For` ignored | `app/rate_limit.py` | All routes (BUG-09 fixed) |
| Security events logging | `app/security_events.py` | Forged webhooks, refused staff sign-ins, code locks, probing |
| CORS allow-list | `app/main.py` | `ALLOWED_ORIGINS` + localhost (dev only) |
| `/docs` hidden in production | `app/main.py` | When `GIGEZEE_ENV=production` |
| Start-up refuses without required secrets | `app/config.py` | Production mode |

### Live API Response Headers (verified 6 Dec via read-only `GET /health`)

| Header | Value |
|--------|-------|
| `Content-Security-Policy` | `default-src 'none'; frame-ancestors 'none'` |
| `Strict-Transport-Security` | `max-age=63072000; includeSubDomains` |
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` |
| `Referrer-Policy` | `no-referrer` |
| `X-Permitted-Cross-Domain-Policies` | `none` |
| `X-Request-Id` | Present |

---

## 4. Backend Start-up Test (Local Postgres)

| Request | Status | Time |
|---------|--------|------|
| Start-up (tables, ALTERs, migrations 003+004, catalog seed) | OK | 6.7 s |
| `GET /` | 200 | 488 ms (first request) |
| `GET /health` | 200 | 6 ms |
| `GET /database-test` | 200 | 11 ms |
| `GET /docs` | 200 | 5 ms |
| `GET /openapi.json` | 200; 181 documented paths | 617 ms |
| `GET /services/` | 200 | 16 ms |
| `GET /config` | 200 | 11 ms |

---

## 5. Validation and Error Handling

| Check | Result |
|-------|--------|
| Part amount < 0 or > ₹10,00,000 | 422 |
| Unknown part status | 422 |
| IDs over 128 characters | 422 |
| Sign-up role other than MEMBER/PARTNER | 422 |
| Sign-up name over 100 characters | Trimmed (not refused) |
| Profile update: empty/over-long name, phone > 20 chars, avatar > 2048 chars | 422 |
| Errors format | `{detail: …}` plain language; structured codes for suspended/unverified |
| `/database-test` failure | Generic "connection failed" (driver error not leaked) |

---

## 6. Automated Test Results (Backend Suites)

| # | Suite | Checks | Result |
|---|-------|--------|--------|
| 1 | Production build (Vite) | Build | PASS |
| 2 | Booking screen logic | 23 | PASS |
| 3 | Booking-for, care hours, catalog | 38 | PASS |
| 4 | AI diagnosis | 27 | PASS |
| 5 | Job photos | 24 | PASS |
| 6 | Nearby partners | 32 | PASS |
| 7 | Open booking | 12 | PASS |
| 8 | GST and ID checks | 43 | PASS |
| 9 | Working hours | 16 | PASS |
| 10 | Admin dashboard | 186 | PASS |
| 11 | Marketplace workflows | 192 | PASS (also 192/192 on Postgres) |
| 12 | Security regressions | 53 | PASS |
| 13 | Security hardening | 108 | PASS |
| **Total** | | **646 + build** | **ALL PASS** |

---

## 7. OWASP API Top 10 (2023) Assessment

| Risk | Result |
|------|--------|
| API1 Broken object-level authorization | Ownership checked in every handler; route sweeps pass (53 checks) |
| API2 Broken authentication | Firebase ID tokens fully verified; staff need verified email + allow-list; 2FA available (manual switch) |
| API3 Broken object property authorization | Bill, part prices, payment status from server — not device (BUG-02, SEC-02 fixed) |
| API4 Unrestricted resource consumption | Body limit, concurrency cap, rate limits, upload size caps |
| API5 Broken function-level authorization | Every `/admin` route needs permission; Viewer refused on every change (sweep) |
| API6 Unrestricted access to sensitive business flows | One Razorpay order per bill; verification codes 5 tries, expiring, single use; booking floods capped |
| API7 Server-side request forgery | Server fetches only fixed hosts (Google certs, Razorpay, Supabase, Twilio, Gnani, Anthropic) |
| API8 Security misconfiguration | Headers verified; production start-up check; CORS allow-list |
| API9 Improper inventory management | 210 routes listed; no old versions served |
| API10 Unsafe consumption of third-party data | Razorpay/Twilio payloads trusted only after signature verification; Razorpay amounts re-read from Razorpay |

---

## 8. API-Specific Open Issues

| ID | Severity | Description |
|----|----------|-------------|
| TC-API-03 | P3 | `/database-test` failure branch not executed (success path only tested) |
| TC-API-05 | — | CORS behaviour from real browser origin not executed (code review only) |
| TC-API-06 | — | Load and concurrency not tested (no isolated environment) |
| BUG-13 | P3 | Fixed: `/database-test` no longer returns driver error text |

---

## 9. Not Tested (API)

- CORS behaviour from a real browser origin
- Expired-token handling against real Google keys
- Pagination limits under large tables
- Database failure part-way through a request
- Concurrent requests under load
- Real Razorpay webhook delivery (test mode only)

---

## 10. Backend API Verdict

**Classification: SOUND — 646 automated checks pass; all OWASP API risks addressed at code level**

The backend is well-structured with comprehensive middleware (rate limiting, request guard, security events, CORS). All 17 public routes reviewed. Production start-up refuses to run without required secrets. **Not tested:** live Razorpay webhook, load testing, real Google token expiry, CORS from browser.

**Blockers for production:** `GIGEZEE_ENV=production` not set on Render; Razorpay live keys not configured.
