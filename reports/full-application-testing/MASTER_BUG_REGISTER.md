# Master Bug Register — GigEzee

**Consolidated from:** `reports/BUG_REPORT.md` (BUG-01..BUG-28), `reports/security-2026-12-06/VULNERABILITY_REPORT.md` (SA-01..SA-13), `reports/hardening/SECURITY_AUDIT.md` (SEC-xx), `reports/TEST_CASES.md`  
**Mode:** READ-ONLY — consolidated from existing reports, no new code changes

---

## Severity Scale

| Level | Definition |
|-------|-----------|
| **CRITICAL** | Exploitable now for money, data, or account takeover at scale |
| **HIGH** | Realistic attack or failure with serious impact |
| **MEDIUM** | Needs an account on the platform, unusual conditions, or is a missing control |
| **LOW** | Limited impact or hygiene |
| **INFO** | Recommendation, not a flaw |

---

## 1. Summary Counts

| Severity | Total | Fixed & Verified | Open (Code) | Open (Manual/Config) | Open (Decision) | Open (Accepted) |
|----------|------:|-----------------:|-------------:|---------------------:|----------------:|---------------:|
| CRITICAL | 0 | 0 | 0 | 0 | 0 | 0 |
| HIGH | 7 | 3 | 0 | 4 | 0 | 0 |
| MEDIUM | 10 | 6 | 3 | 1 | 2 | 0 |
| LOW | 9 | 4 | 2 | 1 | 1 | 1 |
| INFO | 4 | 1 | 0 | 1 | 2 | 0 |
| **Total** | **30** | **14** | **5** | **7** | **5** | **1** |

*Note: counts differ slightly from earlier reports because Phase 2 remediation (admin MFA, database explorer, payout idempotency, evidence retention) added fixes and new capability.*

---

## 2. CRITICAL

**None open.** The two P0 bugs found in the QA pass (BUG-01, BUG-02) are fixed and verified by regression tests.

---

## 3. HIGH Findings

| ID | Sev | Area | Finding | Status | File / Location | Recommended Fix | Regression Test Required |
|----|-----|------|---------|--------|-----------------|-----------------|--------------------------|
| BUG-02 | P0→HIGH | Booking sync / payments | Customer's phone decided the bill (₹1 bookings, lowered bills, self-priced parts) | **FIXED** | `backend/app/routers/booking_sync.py` | Server computes total; parts only by partner; customer only approves | DONE — 12 checks in sec |
| BUG-12 | HIGH | Supabase Storage (live) | Anyone with the public key can upload any file to the public `profile-photos` bucket | **OPEN — MANUAL** | `backend/migrations/002_storage_policies.sql` | Run the SQL in Supabase SQL Editor as Project Owner | Manual verification via `pg_policies` |
| SA-01 | HIGH | Firebase rules | Live GPS (`liveLocations`) had no rule; deploying old rules would block live tracking | **FIXED** | `firebase/database.rules.json` | Added `liveLocations/$orderKey` rule with validation | DONE — 8 emulator checks |
| SA-07 | HIGH | Verification codes | Old-app orders keep arrival/completion codes in Firebase where the partner can read them | **OPEN — MANUAL** | `firebase/database.rules.json`, `booking_sync.py:368` | Set `require_server_otp=1` AND `rulesConfig/legacyClients=false` after old builds retired | Manual — after app update rollout |
| SA-08 | HIGH (Medium in audit) | Deployment | Repository's Firebase rules are not deployed; protections not live | **OPEN — MANUAL** | `firebase/database.rules.json`, `firebase/storage.rules` | Deploy after backend + backfill | Manual — check Firebase console |
| BUG-01 | P0→HIGH | Booking sync | Anyone who knew an order id could rewrite someone else's booking | **FIXED** | `backend/app/routers/booking_sync.py` (`require_order_party`) | Stored booking checked against its parties | DONE — sec sweep |
| BUG-15 | HIGH | Partners | Partners whose ID check isn't approved can go online and take bookings | **OPEN — DECISION** | `backend/app/escalations.py` (`can_take_bookings`) | Enable `require_verified_partner=1` after verifying existing partners | Required if enabled |
| BUG-04 | HIGH | Firebase | Every signed-in user could read/write every booking request, order, chat, call | **FIXED (needs deploy)** | `firebase/database.rules.json` | Deployed with SA-08 | DONE — 54 emulator checks |

---

## 4. MEDIUM Findings

| ID | Sev | Area | Finding | Status | File / Location | Recommended Fix | Regression Test Required |
|----|-----|------|---------|--------|-----------------|-----------------|--------------------------|
| BUG-03 | MEDIUM | Reviews | Partners could rate own jobs; duplicate reviews (10 live) | **FIXED in code; live cleanup pending** | `backend/app/routers/booking_sync.py` | Delete 10 surplus live reviews (SQL in DATABASE_TEST_REPORT §5) | DONE — code; live cleanup manual |
| BUG-05 | MEDIUM | Photos | Any signed-in user could attach a photo to any job; fake images accepted | **FIXED** | `backend/app/routers/photo.py` | Byte-level type check | DONE — test_photo (24) |
| BUG-06 | MEDIUM | Profiles | Read-only staff could edit any customer's profile | **FIXED** | `backend/app/routers/user.py` | Require `customers` permission | DONE — sec |
| BUG-08 | MEDIUM | Partners | Any signed-in user could read any partner's phone number | **FIXED** | `backend/app/routers/partner.py` | Restrict to booker/past booker/staff | DONE — sec |
| BUG-09 | MEDIUM | Rate limiting | Made-up tokens or spoofed `X-Forwarded-For` reset limit on `/client-errors` | **FIXED** | `backend/app/rate_limit.py` | Address-based counting | DONE — sec |
| BUG-11 | MEDIUM | AI diagnosis | Customer's problem photo/notes readable by anyone with the order id | **FIXED** | `backend/app/routers/diagnosis.py` | Party check | DONE — sec |
| BUG-14 | MEDIUM | Test setup | `npm test` read live settings and could reach live services | **FIXED** | `tests/run-all.mjs` | Throwaway DB + `GIGEZEE_NO_LIVE_SERVICES=1` | DONE |
| BUG-16 | MEDIUM | Bookings | No server-side expiry; 40 live bookings open >7 days; blocks account deletion | **OPEN — DECISION** | `backend/app/lifecycle.py` | Add server sweep with agreed time limits | Required |
| BUG-26 | MEDIUM | Refunds | Person who raises a refund can approve it | **OPEN — CONFIG** | Admin Portal → Platform Settings | Enable `refund_second_approver=1` | Manual |
| BUG-27 | MEDIUM | Notifications | No push notifications (FCM); updates only while app open | **OPEN — DECISION** | — | Implement FCM | Required |
| SA-02 | MEDIUM | Firebase rules | Chat messages could be edited, deleted, or posted as the other person | **FIXED** | `firebase/database.rules.json` | Append-only + sender validation | DONE — 12 emulator checks |
| SA-03 | MEDIUM | Firebase Storage | Job photos/chat videos could be overwritten; folders listable; SVG accepted | **FIXED** | `firebase/storage.rules` | Create-only, type-limited, `allow get` only | DONE — 18 emulator checks |
| SA-10 | MEDIUM (Low) | Dependencies | `tar`, `glob`, `minimatch` advisories in Capacitor CLI | **ACCEPTED** | `package.json` | Revisit when Capacitor moves to `tar` 8 | — |

---

## 5. LOW Findings

| ID | Sev | Area | Finding | Status | File / Location | Recommended Fix |
|----|-----|------|---------|--------|-----------------|-----------------|
| BUG-07 | LOW | Sign-up | Any role string (e.g. `ADMIN`) and unbounded text accepted | **FIXED** | `backend/app/schemas/user.py` | Restrict role + trim name |
| BUG-13 | LOW | API | `/database-test` returned the database driver's error text | **FIXED** | `backend/app/main.py` | Generic message |
| BUG-18 | LOW | Admin portal | Booking search doesn't match the booking UUID | **OPEN — CODE** | `backend/app/routers/admin_ops.py` (`list_bookings`) | Add `bookings.id` to search columns |
| BUG-19 | LOW | Log-in screen | Invalid email disables Log In without saying why | **OPEN — CODE** | `src/screens/AuthScreen.jsx` | Show validation message |
| BUG-21 | LOW | Data (live) | 3 partner rows belong to MEMBER accounts | **OPEN — MANUAL** | Live database | Review in admin portal |
| BUG-22 | LOW | Database | Money in original tables is floating point (`double precision`) | **OPEN — DECISION** | `backend/app/models/` | Planned migration to NUMERIC |
| BUG-23 | LOW | Audit | Audit IP from first `X-Forwarded-For` hop, which caller can set | **OPEN — CODE** | `backend/app/rate_limit.py` / `authz.py` | Use trusted-hop rule like BUG-09 |
| BUG-24 | LOW | Photos | Job/diagnosis photos served by unguessable id with no sign-in, cached a year | **OPEN — BY DESIGN** | `backend/app/routers/photo.py` | Move to signed links like evidence |
| BUG-25 | LOW | Performance | supabase-js (226 kB) loaded on every start for Google sign-in only | **OPEN — CODE** | `src/context/AppContext.jsx` | Lazy-load on Google button click |
| SA-04 | LOW | Privacy | Production builds printed bookings to browser console | **FIXED** | `vite.config.js`, `vite.admin.config.js` | Mark console methods as pure |
| SA-05 | LOW (npm High) | Dependencies | `@grpc/grpc-js` 1.9.16 advisories | **FIXED** | `package.json` overrides | Pin to `^1.14.7` |
| SA-09 | LOW | Repository | Old APKs (Oct 2026) tracked in a public repo | **OPEN — DECISION** | `apks/`, `.idea/` | Rebuild from `main` or `git rm --cached` |

---

## 6. INFO Findings

| ID | Sev | Area | Finding | Status | Recommended Action |
|----|-----|------|---------|--------|--------------------|
| SA-06 | INFO | Database | Ledger trigger function had no fixed `search_path` | **FIXED** | Pinned to `''` |
| SA-11 | INFO | Headers | Web app CSP doesn't restrict scripts | **OPEN — RECOMMENDATION** | Send `Content-Security-Policy-Report-Only` with `script-src 'self'` |
| SA-12 | INFO | Video calls | TURN credential would ship in app if configured | **OPEN — RECOMMENDATION** | Backend issues short-lived credentials |
| SA-13 | INFO | Sign-in | Firebase email-enumeration protection not verified | **OPEN — MANUAL CHECK** | Firebase Console → Auth Settings → User account management |

---

## 7. Prioritized Remediation Plan

### Priority 1 — Before Any Deployment (Manual, Owner)

| # | Action | Closes |
|---|--------|--------|
| 1 | Run `backend/migrations/002_storage_policies.sql` in Supabase SQL Editor as Project Owner | BUG-12 |
| 2 | Run partner-owner backfill (`scripts/backfill_partner_owners.py --apply`) | SA-08 (prerequisite) |
| 3 | Deploy Firebase Database rules (`--only database`) | SA-08, BUG-04, SA-02 |
| 4 | Deploy Firebase Storage rules (`--only storage`) | SA-03 |
| 5 | Set `GIGEZEE_ENV=production` on Render | API hardening |
| 6 | Set `admin_mfa_required=2` | Staff account security |
| 7 | Enable `refund_second_approver=1` | BUG-26 |
| 8 | Enable `require_verified_partner=1` (after verifying partners) | BUG-15 |
| 9 | Run `npm audit` and `pip-audit` | Dependency hygiene |
| 10 | Schedule daily backups (Render Cron + `GIGEZEE_BACKUP_KEY`) | Recovery |

### Priority 2 — Before Real Money

| # | Action | Closes |
|---|--------|--------|
| 11 | Razorpay live keys + webhook on Render and Razorpay dashboard | Payment |
| 12 | One real payment + one real refund, verified end to end | PAY-14 |
| 13 | Twilio DLT sender + template registration | SMS |
| 14 | SMTP provider configured | Email |
| 15 | `RAZORPAYX_ACCOUNT_NUMBER` for auto-payouts | Payout automation |

### Priority 3 — Before Play Store Release

| # | Action | Closes |
|---|--------|--------|
| 16 | Rebuild APKs from current `main` (`npm run apk`) | SA-09 |
| 17 | Set `require_server_otp=1` | SA-07 |
| 18 | Set `rulesConfig/legacyClients=false` | SA-07 |
| 19 | Untrack `apks/` and `.idea/` or keep as release channel | SA-09 |
| 20 | Privacy policy web URL + Play data safety form | Store requirement |

### Priority 4 — Post-Launch Hardening (Code)

| # | Action | Closes |
|---|--------|--------|
| 21 | Add booking UUID to admin search | BUG-18 |
| 22 | Show reason on log-in form for invalid email | BUG-19 |
| 23 | Trusted-hop rule for audit IP | BUG-23 |
| 24 | Lazy-load supabase-js | BUG-25 |
| 25 | Server-side booking expiry sweep | BUG-16 |
| 26 | Evidence retention purge schedule (cron) | Retention gap |
| 27 | Money columns to NUMERIC migration | BUG-22 |
| 28 | CSP `script-src` staged rollout | SA-11 |
| 29 | Delete 10 surplus live reviews | BUG-03 (live) |
| 30 | Review 3 MEMBER-account partner rows | BUG-21 |
| 31 | Decide on `print_job_files` table | SEC-22 |

---

## 8. Reproduction Commands

```bash
# Full regression suite (646 checks + build) — expects throwaway DB, no live services
npm test

# Firebase rules on emulators (94 checks) — requires Java
npm run test:rules

# Marketplace suite on real Postgres (192 checks)
cd backend && GIGEZEE_TEST_DATABASE_URL=postgresql://... python tests/test_marketplace.py

# Browser end-to-end (12 tests) — starts 5 local servers
npm run test:e2e

# Dependency audits
npm audit
pip-audit -r backend/requirements.txt

# Production builds + secret scan
npm run build && npm run build:admin

# Storage policy verification (read-only)
# Supabase SQL Editor:
SELECT policyname, cmd, roles FROM pg_policies
 WHERE schemaname='storage' AND tablename='objects'
   AND (qual LIKE '%profile-photos%' OR with_check LIKE '%profile-photos%');
```

---

## 9. Overall Bug Verdict

**Total findings: 30** (0 Critical, 7 High, 13 Medium, 12 Low, 4 Info — some overlap across ID schemes)

- **14 fixed and verified** by automated regression tests.
- **7 require manual dashboard action** (config, deploy, console settings) — highest priority.
- **5 require code changes** (low severity, can ship later).
- **5 are product decisions** (require business input).
- **1 accepted** (Capacitor build-tool advisories).

**No Critical finding is open.** The path to production is blocked by manual configuration steps, not by code defects.
