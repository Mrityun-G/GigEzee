# Deployment Readiness Report — GigEzee

**Source:** `GO-LIVE.md`, `reports/security-2026-12-06/DEPLOYMENT_SECURITY_CHECKLIST.md`, `reports/security-2026-12-06/PRODUCTION_READINESS_REPORT.md`  
**Mode:** READ-ONLY — source inspection + documentation review  
**Nothing deployed** (per safety rules)

---

## 1. Deployment Topology

| Component | Host | URL | Plan |
|-----------|------|-----|------|
| Backend API | Render | `https://koodam-api.onrender.com` | Free (spins down when idle) |
| Customer App | Vercel | `https://koodam-app.vercel.app` | Pro |
| Admin Portal | Vercel | `https://gigezee-admin-portal.vercel.app` | Pro |
| Repo | GitHub | `Mrityun-G/GigEzee` | Public |

---

## 2. Deployment Checklist (Ordered)

### Phase A — Ship Code Branch

| # | Action | Status | Evidence |
|---|--------|--------|----------|
| 1 | Merge `security/audit-2026-12-06` PR | **DONE** | Commit `03bb87b` merged (per memory) |
| 2 | Rebuild admin portal if not auto-redeploy | PENDING | `npm run build:admin` |

### Phase B — Firebase (After A)

| # | Action | Status | Evidence |
|---|--------|--------|----------|
| 3 | Partner-owner backfill (dry run, then --apply) | PENDING | `scripts/backfill_partner_owners.py` |
| 4 | Deploy Database rules | PENDING | `npx firebase-tools@13 deploy --only database --project koodam-5c95e` |
| 5 | Deploy Storage rules | PENDING | `npx firebase-tools@13 deploy --only storage --project koodam-5c95e` |
| 6 | Email enumeration protection | PENDING | Firebase Console → Auth Settings |

### Phase C — Render (Backend)

| # | Action | Status | Evidence |
|---|--------|--------|----------|
| 7 | `RAZORPAY_WEBHOOK_SECRET` set | DONE | Checked 6 Dec: 400 to non-JSON body |
| 8 | `GIGEZEE_SECRET_KEY` set | DONE | Checked 6 Dec (32+ chars) |
| 9 | `ALLOWED_ORIGINS` includes both domains | DONE | CORS preflight returns 200 |
| 10 | `GIGEZEE_ENV=production` | PENDING | Last step — server refuses without required settings |

### Phase D — Supabase

| # | Action | Status | Evidence |
|---|--------|--------|----------|
| 11 | Run `002_storage_policies.sql` | PENDING | BUG-12 / SEC-18 — SQL written, not applied |
| 12 | Decide on `print_job_files` table | PENDING | SEC-22 — don't drop without checking |

### Phase E — Admin Portal Settings

| # | Action | Status | Evidence |
|---|--------|--------|----------|
| 13 | Admin MFA (`admin_mfa_required` = 1, then 2) | PENDING | Platform Settings |
| 14 | Refund second approver (`refund_second_approver`=1) | PENDING | Platform Settings |
| 15 | Verified-partner-only booking (`require_verified_partner`=1) | PENDING | After existing partners verified |

### Phase F — After All Phones Updated

| # | Action | Status | Evidence |
|---|--------|--------|----------|
| 16 | Rebuild and republish APKs | PENDING | `npm run apk` — or untrack APKs (SA-09) |
| 17 | `require_server_otp` = 1 | PENDING | Platform Settings |
| 18 | `rulesConfig/legacyClients` = false | PENDING | Firebase Console |

### Phase G — Before Real Money

| # | Action | Status | Evidence |
|---|--------|--------|----------|
| 19 | Razorpay live keys + webhook | PENDING | One real payment + refund |

### Phase H — Ongoing

| # | Action | Status | Evidence |
|---|--------|--------|----------|
| — | Daily encrypted backups | PENDING | Render Cron Job + `GIGEZEE_BACKUP_KEY` |
| — | Monthly `npm audit` + `pip-audit` | PENDING | — |
| — | Weekly Security Events review | PENDING | Admin portal |

---

## 3. Environment Variables Required for Production

### Backend (Render)

| Variable | Required | Status |
|----------|----------|--------|
| `DATABASE_URL` | Yes | — |
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | Yes | — |
| `FIREBASE_PROJECT_ID` | Yes | — |
| `ALLOWED_ORIGINS` | Yes | Set (2 domains) |
| `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` | Yes | Test keys currently |
| `GNANI_API_KEY` | If voice | Not set |
| `GIGEZEE_TRUST_FEE` | Default 20 | — |
| `GIGEZEE_PLATFORM_COMMISSION_PERCENT` | Default 10 | — |
| `GIGEZEE_ADMIN_EMAILS` | Yes | — |
| `GIGEZEE_RATE_AUTH/WRITE/READ` | Defaults | — |
| `GIGEZEE_BACKUP_DIR` / `GIGEZEE_BACKUP_KEEP` | For backups | — |
| `GIGEZEE_IVR_NUMBER` / `GIGEZEE_IVR_PUBLIC_URL` | If IVR | Not set |
| `TWILIO_AUTH_TOKEN` | If SMS | Not set |
| `GIGEZEE_SECRET_KEY` | Yes (32+ chars) | Set |
| `RAZORPAY_WEBHOOK_SECRET` | Yes | Set |
| `RAZORPAYX_ACCOUNT_NUMBER` | If auto-payout | Not set |
| `TWILIO_ACCOUNT_SID` / `TWILIO_SMS_FROM` | If SMS | Not set |
| `SMTP_HOST/PORT/USER/PASSWORD/FROM` | If email | Not set |
| `SUPABASE_EVIDENCE_BUCKET` | Default `gigezee-evidence` | — |
| `FIREBASE_SERVICE_ACCOUNT` / `FIREBASE_DATABASE_URL` | If server codes | Not set |
| `GIGEZEE_ENV` | Yes — must be `production` | NOT SET |
| `GIGEZEE_TRUSTED_PROXY_HOPS` | Default 1 | — |
| `GIGEZEE_LOG_LEVEL` | Default INFO | — |
| `GIGEZEE_BACKUP_KEY` | For backups | — |

### Frontend (Vercel)

| Variable | Required | Status |
|----------|----------|--------|
| `VITE_FIREBASE_*` (7 vars) | Yes | — |
| `VITE_BACKEND_URL` | Yes | Set in `.env.production` |
| `VITE_SUPABASE_URL` / `VITE_SUPABASE_ANON_KEY` | Yes | — |
| `VITE_RAZORPAY_KEY_ID` | Yes | — |
| `VITE_GA_MEASUREMENT_ID` | Optional | Not set |
| `VITE_SENTRY_DSN` | Optional | Not set |
| `VITE_APP_VERSION` | Optional | Not set |
| `VITE_OSRM_URL` | Optional | Not set |
| `VITE_TURN_URLS/USERNAME/CREDENTIAL` | Optional | Not set |
| `ANTHROPIC_API_KEY` | If real AI | Not set — fake AI active |
| `GIGEZEE_FAKE_AI` | Dev only | Must NOT be on in production |
| `VITE_ADMIN_PORTAL_URL` | If portal forwarding | Not set |

---

## 4. Production Readiness by Stage

| Stage | Ready? | What It Takes |
|-------|--------|---------------|
| Keep running as today (test payments, small real user set) | **Yes, once branch merged** | Checklist A |
| Open to public, test payments | **Yes, after Firebase + Render steps** | Checklist A–C + Supabase step 11 |
| Real money | **Not yet** | Above + live Razorpay keys + webhook + real payment/refund |
| Fully hardened | **Later** | Old apps retired, server codes forced, legacy rule off (Checklist F) |

---

## 5. Deployment Blockers

| Blocker | Severity | Action Required |
|---------|----------|-----------------|
| `profile-photos` public upload policy | P1 | Run `002_storage_policies.sql` in Supabase as Owner |
| Firebase rules not deployed | P1 | Deploy database + storage rules |
| Partner-owner backfill not run | P1 | Run `scripts/backfill_partner_owners.py --apply` |
| `GIGEZEE_ENV=production` not set | P2 | Set on Render (last, after 7–9) |
| `admin_mfa_required` not set to 2 | P2 | Set in Admin Portal |
| `require_server_otp` not set to 1 | P1 | Set in Admin Portal (after phones updated) |
| `rulesConfig/legacyClients` not false | P1 | Set in Firebase Console (after phones updated) |
| Razorpay live keys not configured | P1 | Before real money |
| Twilio DLT not registered | P2 | Before SMS goes live |
| SMTP not configured | P2 | Before email notifications |
| APKs not rebuilt from current code | P2 | `npm run apk` |
| Daily backups not scheduled | P2 | Render Cron Job |

---

## 6. Rollback Plan

| Component | Rollback Method |
|-----------|-----------------|
| Firebase rules | Redeploy previous `firebase/database.rules.json` and `firebase/storage.rules` from git; Firebase console keeps history |
| Backend code | Git revert + Render redeploy previous commit |
| Supabase storage policy | Re-run SQL with previous permissive policy (NOT recommended — security regression) |
| Environment variables | Revert in Render dashboard |
| Admin portal settings | Toggle settings back in portal |

---

## 7. Deployment Verdict

**Classification: NOT READY FOR PRODUCTION DEPLOYMENT**

Critical manual steps remain:
1. Supabase storage policy (`002_storage_policies.sql`) — BUG-12
2. Firebase Database + Storage rules deployment — SA-08
3. Partner-owner backfill — prerequisite for Firebase rules
4. `GIGEZEE_ENV=production` on Render
5. Admin MFA, refund approver, verified-partner settings
6. Razorpay live keys + webhook (before real money)

**Do not deploy anything until these are completed.**
