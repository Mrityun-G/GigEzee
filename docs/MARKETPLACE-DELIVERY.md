# Marketplace upgrade: what was delivered

Companion documents:

- `docs/MARKETPLACE-ARCHITECTURE.md`: what existed, the gaps, the design.
- `docs/ADMIN-PORTAL.md`: admin login, roles, setting up the first Super
  Admin, deploying the portal.
- `docs/API.md`: every new and changed endpoint.
- `GO-LIVE.md` §10: the deployment steps, in order.

Committed as `971bfe6` on `marketplace-admin-portal`. The QA pass of
2 December 2026 (branch `qa/full-test-pass`) tested it end to end and
fixed what it found: see `reports/FINAL_QA_REPORT.md` and
`reports/BUG_REPORT.md`.

## 1. Files

### Backend: new

| File | Purpose |
|---|---|
| `backend/app/otp.py` | Issues and checks arrival and completion codes: 6 digits, salted HMAC only, expiry, attempt lock, issue rate limit, attempt log, staff override. |
| `backend/app/lifecycle.py` | Booking lifecycle statuses, status history, writing verified steps to the live Firebase order and `orderVerifications/`. |
| `backend/app/evidence_store.py` | Private Supabase bucket uploads (never overwrite), signed links, file type sniffing, database fallback for local runs. |
| `backend/app/ledger.py` | Double-entry, idempotent, append-only journal posting. |
| `backend/app/payments_core.py` | One path for recording captured, failed, cash and duplicate payments. |
| `backend/app/messaging.py` | In-app notifications, Twilio SMS, SMTP email, delivery log with masked destinations; code texts never stored. |
| `backend/app/admin_sessions.py` | Server-side admin sessions: hashed tokens, idle and absolute expiry, revocation. |
| `backend/app/disputes.py` | Complaint history and the Disputed status. |
| `backend/app/secrets_util.py` | Derived keys for code hashing and link signing. |
| `backend/app/schema_upgrade.py` | Applies the migration at startup in the right order. |
| `backend/app/models/verification.py`, `evidence.py`, `finance.py`, `dispute.py` | The new tables. |
| `backend/app/routers/jobs.py` | Customer and partner job endpoints. |
| `backend/app/routers/admin_jobs.py`, `admin_evidence.py`, `admin_finance.py`, `admin_disputes.py`, `admin_dashboard.py` | Admin portal endpoints. |
| `backend/migrations/003_marketplace.sql` | The SQL migration. |
| `backend/tests/test_marketplace.py` | The eight workflows end to end (SQLite or Postgres). |

### Backend: changed

`main.py` (routers, migration at startup), `authz.py` (Operations role,
new permissions, role overrides, sessions on every admin endpoint,
suspended accounts read-only), `app_config.py` (platform settings, new
complaint reasons), `routers/payment.py` (transactions, ledger, webhook,
failure reports), `routers/payouts.py` (ledger, approval, investigation
holds, refund recoveries), `routers/booking_sync.py` (server code mode,
status guard, lifecycle), `routers/escalations.py` and `escalations.py`
(dispute history), `routers/admin_core.py` (sessions, role editing),
`routers/admin_ops.py` and `admin_people.py` (lifecycle, account status),
`routers/app_config.py` (server code flags in `/config`),
`ivr/phone_bookings.py` (keeps the fixed code), models `user`, `partner`,
`booking_detail`, `escalation`, `staff`, `notification`, `__init__`,
`schemas/user.py`, `migrations/002_row_level_security.py` (new tables),
`tests/dev_admin_demo.py` (new routers and data), and two older test files
(sessions switched off for them; two expectations updated for the new
"Payout sent" notification and the Operations role).

### Frontend: new

| File | Purpose |
|---|---|
| `src/admin/sections/Dashboard.jsx` | Super Admin dashboard. |
| `src/admin/sections/PartnerVerification.jsx`, `Payments.jsx`, `PartnerPayouts.jsx`, `Ledger.jsx`, `OtpLogs.jsx`, `ServiceEvidence.jsx`, `Disputes.jsx`, `Refunds.jsx`, `Reviews.jsx`, `AuditLogs.jsx`, `Integrity.jsx` | The new portal pages. |
| `src/admin/sections/portalPanels.jsx` | Sessions, editable role matrix, platform settings, SMS/email deliveries. |
| `src/admin/marketplace.jsx` | Booking lifecycle and verification controls, timeline, evidence gallery, account suspension. |
| `src/components/PartnerJobPanel.jsx` | Partner: arrival, evidence at each stage, notes, start, completion, problem report. |
| `src/components/CustomerCodePanel.jsx` | Customer: arrival and completion codes, problem description. |
| `vite.admin.config.js`, `admin-portal/vercel.json`, `admin-portal/README.md` | The separate portal build and deployment. |
| `firebase/rules.test.cjs` | Database rules tests on the Firebase emulator. |

### Frontend: changed

`src/admin/AdminApp.jsx` (sessions, grouped permission-aware sidebar,
server idle limit), `api.js` (session header, session loss, signed
links, uploads), `main.jsx` (forward to the portal URL), `format.js`,
`ui.jsx`, `inspectors.jsx`, sections `index.js`, `Bookings.jsx`,
`Notifications.jsx`, `StaffAccess.jsx`, `SystemSettings.jsx`;
`src/context/AppContext.jsx` (server code mode for new bookings, no
phone-side rotation for them, suspended accounts can't book),
`src/lib/authorizedFetch.js` (structured errors, staff sessions for the
in-app staff screen), `src/screens/LiveTrackingScreen.jsx`,
`src/screens/PartnerDashboard.jsx`.

### Configuration and docs

`firebase/database.rules.json` (now deployable; server-code protections),
`firebase.json` (emulator ports), `package.json` (`build:admin`,
`dev:admin`, `test:rules`), `.gitignore`, `.env.example`,
`backend/.env.example`, `tests/run-all.mjs`, `GO-LIVE.md`, and the four
documents in `docs/`.

## 2. Migrations

`backend/migrations/003_marketplace.sql`, applied automatically at
backend start and safe to re-run. It can also be pasted into the
Supabase SQL editor. It adds 14 tables and 12 columns, CHECK
constraints, indexes, a partial unique index (a stage is verified once),
the ledger's append-only trigger, row level security with the browser
roles' grants revoked, and the private `gigezee-evidence` bucket with a
restrictive storage policy.

## 3. Environment variables

| Where | Name | Needed for |
|---|---|---|
| Render | `GIGEZEE_SECRET_KEY` | Code hashing and file-link signing (strongly recommended). |
| Render | `RAZORPAY_WEBHOOK_SECRET` | The webhook. |
| Render | `FIREBASE_SERVICE_ACCOUNT`, `FIREBASE_DATABASE_URL` | Server codes (and already phone booking and chats). |
| Render | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_SMS_FROM` or `TWILIO_MESSAGING_SERVICE_SID` | Codes and updates by SMS (optional). |
| Render | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Updates by email (optional). |
| Render | `SUPABASE_EVIDENCE_BUCKET` | Bucket name (default `gigezee-evidence`). |
| Render | `ALLOWED_ORIGINS` | Add the portal's address. |
| Vercel (customer app only) | `VITE_ADMIN_PORTAL_URL` | The portal's address, so `/admin` forwards there. |
| Vercel (portal) | `VITE_BACKEND_URL`, the seven `VITE_FIREBASE_*` | Same values as the customer app. |

## 4. Test results

All run on 2 December 2026 against this working tree.

| What | Command | Result |
|---|---|---|
| Whole project: app build and 10 backend suites | `npm test` | All 11 steps pass. Admin dashboard 186/186, marketplace workflows 192/192, and the 8 older suites unchanged. |
| Marketplace workflows on real Postgres 16.2, with the real migration, constraints and trigger | `GIGEZEE_TEST_DATABASE_URL=postgresql://…localhost… python tests/test_marketplace.py` | 192/192 |
| Upgrading a database built and filled by the previous code, started twice | scratch script | 15/15: columns added, existing rows kept, RLS on, grants revoked, ledger refuses UPDATE and DELETE, a stage can't be verified twice, backfill posts once |
| Firebase database rules on the emulator | `npm run test:rules` | 19/19: older orders unaffected; server-code orders can't be started or completed by a device, can't forge or remove verification, can't drop their mode |
| Every admin portal section in headless Chromium against the demo API | scratch Playwright script | 24 sections, 0 errors |
| Partner and customer job panels in two browser pages against the real job routers | scratch Playwright script | 16/16: arrival by SMS code, wrong code refused, before photo, start, during and after photos, completion by a separate code, booking completed |

The eight workflows in the brief, as covered by `test_marketplace.py`:

1. **Customer payment:** order recorded, forged signature refused,
   payment verified with Razorpay, recorded once, balanced ledger journal,
   webhook replay ignored, bad webhook signature refused, second payment
   flagged as a duplicate, failed payment recorded with its reason, admin
   sees the transaction.
2. **Partner arrival:** code by SMS to the registered number, customer's
   own code, wrong code refused with tries left, verification recorded
   with the partner, no code anywhere in the database.
3. **Service evidence:** wrong file types refused, before photos required
   to start, stage windows enforced, signed links work, tampered and
   expired links refused.
4. **Job completion:** a separate code, the arrival code refused, expiry,
   lock after five wrong tries, completion recorded, used code refused.
5. **Partner payout:** approval required, bank numbers masked for
   non-finance, paid with UTR, ledger shows nothing owed afterwards,
   partner notified.
6. **Dispute:** complaint, partner reply, escalation marks the booking
   Disputed, the evidence case shows all twelve parts, review never
   changes payment, investigation, refund raised by support and approved
   by finance, partner recovery, booking Refunded, full dispute history.
7. **Admin security:** non-staff refused, no session refused, made-up and
   someone else's session refused, sign-out and idle expiry end sessions,
   tokens stored only as hashes, viewer refused six kinds of change,
   revoked session stops working, role narrowing applies at once, staff
   never get codes, suspended customers can't change anything.
8. **Data integrity:** every paid booking and payout in the ledger,
   journals balance, trial balance holds, money held reconciles, a
   completion the server didn't verify is detected, backfill is
   idempotent.

## 5. Known limitations and pending integrations

- **Payment is still taken after the work**, as the app already did, not
  at booking. Paying at booking would change how extra parts are billed
  and needs a product decision.
- **External services were tested with fakes.** Razorpay (orders,
  captures, refunds, webhooks), Twilio and SMTP need one end-to-end run
  in Razorpay test mode and with real SMS before launch. Indian SMS needs
  a DLT-registered sender and template.
- **Supabase Storage** was exercised through the database fallback; the
  private-bucket upload and signed-URL code needs one check against the
  real project (the bucket is created on first upload).
- **Older APKs and phone bookings keep app-side codes.** Turn on "Require
  server codes for every booking" once every phone runs the update. Phone
  bookings keep the code read out on the call.
- **Complaint photos:** done in the QA pass. The complaint panel on the
  customer's bill takes a photo or video when reporting and while the
  complaint is open.
- **Firebase orders readable by any signed-in user:** closed in the QA
  pass for new orders, booking requests, chats and calls (BUG-04). It
  needs the rollout in `reports/FINAL_QA_REPORT.md` §6; orders from older
  app versions keep the old rule until `rulesConfig/legacyClients` is
  set to false.
- **The evidence retention purge is a button**, not a schedule.
- **Refunds allow self-approval.** It is recorded in the audit log; a
  second approver can be enforced later.
- **Discounts:** the payments table has a discount column, but the app
  has no discount or coupon logic to fill it.
- **The rate limiter is per process** (unchanged; see GO-LIVE).
