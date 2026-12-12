# Production Readiness Checklist — GigEzee

**Source:** Consolidated from all reports in `reports/full-application-testing/`  
**Mode:** READ-ONLY — nothing deployed

---

## Critical Path (Must Complete Before Any Deployment)

| # | Task | Owner | System | Evidence Required |
|---|------|-------|--------|-------------------|
| 1 | Run `backend/migrations/002_storage_policies.sql` in Supabase SQL Editor as Project Owner | Owner (you) | Supabase Storage | `pg_policies` shows exactly one policy: `profile photos are readable` |
| 2 | Run partner-owner backfill (`scripts/backfill_partner_owners.py --apply`) | Owner (you) | Firebase RTDB | Script output confirms partners linked |
| 3 | Deploy Firebase Database rules | Owner (you) | Firebase | Firebase Console → Realtime Database → Rules shows no public warning |
| 4 | Deploy Firebase Storage rules | Owner (you) | Firebase | Firebase Console → Storage → Rules deployed |
| 5 | Set `GIGEZEE_ENV=production` on Render | Owner (you) | Render | `GET /docs` returns 404; no CONFIG errors in deploy log |
| 6 | Set `admin_mfa_required=2` | Owner (you) | Admin Portal → Platform Settings | All staff forced to set up authenticator |
| 7 | Enable `refund_second_approver=1` | Owner (you) | Admin Portal → Platform Settings | Setting toggled on |
| 8 | Enable `require_verified_partner=1` (after verifying partners) | Owner (you) | Admin Portal → Platform Settings | Setting toggled on |

---

## Before Real Money Flows

| # | Task | Owner | System | Evidence Required |
|---|------|-------|--------|-------------------|
| 9 | Razorpay live keys + webhook | Owner (you) | Razorpay + Render | Live keys set; webhook URL added; `RAZORPAY_WEBHOOK_SECRET` set |
| 10 | One real payment + one real refund | Owner (you) | Razorpay + Backend | Booking, ledger, admin Payments page agree |
| 11 | Twilio DLT sender + template | Owner (you) | Twilio Console | DLT registration approved |
| 12 | SMTP provider configured | Owner (you) | Any SMTP | Password reset emails deliver |
| 13 | `RAZORPAYX_ACCOUNT_NUMBER` (optional, auto-payouts) | Owner (you) | RazorpayX | Partner withdrawals paid automatically |

---

## Before Play Store Release

| # | Task | Owner | System | Evidence Required |
|---|------|-------|--------|-------------------|
| 14 | Rebuild APKs from current `main` (`npm run apk`) | Your friend | Android | New APKs built |
| 17 | Set `require_server_otp=1` | Owner (you) | Admin Portal → Platform Settings | Server-issued codes forced |
| 18 | Set `rulesConfig/legacyClients=false` | Owner (you) | Firebase Console → RTDB → Data | Old app builds blocked |
| 19 | Privacy policy web URL + Play data safety form | Owner (you) | Play Console | Store listing complete |

---

## Ongoing Operations

| # | Task | Frequency | Owner |
|---|------|-----------|-------|
| 20 | Daily encrypted backups (`backup_database.py`) | Daily | Owner |
| 21 | Test restore into scratch database | Monthly | Owner |
| 22 | `npm audit` | Monthly | Your friend |
| 23 | `pip-audit -r backend/requirements.txt` | Monthly | Your friend |
| 24 | Security Events review | Weekly | Admin |

---

## Production Readiness Decision Gates

| Gate | Condition | Status |
|------|-----------|--------|
| Gate 1: Code merged | `security/audit-2026-12-06` merged to `main` | ✅ DONE (commit `03bb87b`) |
| Gate 2: Storage secured | `002_storage_policies.sql` applied | ❌ PENDING |
| Gate 3: Firebase rules deployed | Database + Storage rules live | ❌ PENDING |
| Gate 4: Partner links backfilled | `partnerOwners` populated | ❌ PENDING |
| Gate 5: Production env | `GIGEZEE_ENV=production` on Render | ❌ PENDING |
| Gate 6: Staff MFA | `admin_mfa_required=2` | ❌ PENDING |
| Gate 7: Real payments | Razorpay live + webhook + real test | ❌ PENDING |
| Gate 8: Apps updated | APKs rebuilt; `require_server_otp=1`; `legacyClients=false` | ❌ PENDING |

**Current classification: NOT READY FOR PRODUCTION** — Gates 2–8 not yet complete.
